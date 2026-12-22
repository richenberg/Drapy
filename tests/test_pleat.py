"""The shape fixture: a pleat, and the cloth the stretch band lets vanish.

Every other fixture in this folder asks the same question, whether the cloth
reaches the body. That is why the three stages that preserve shape, overlapping
shape matching, as rigid as possible and self collision, could all be measured
and none of them could be turned on: on a fixture about reach a stage about
shape has nothing to win and the bust to lose.

This one asks the other question. The body is a plain cylinder and the garment
is an accordion pleated band around it, a cuff or a skirt, already within
6 mm of the body at its valleys. **Reaching the body is free here.** Every
configuration below ends at the same minimum clearance, 2 mm, and that is
checked rather than assumed, because a comparison where one side also fits
better is not a comparison about shape.

What the fixture exposes is that **the stretch band is not holding**. Asked to
tighten, the springs end with about two thirds of the garment's surface area
and a pleat flattened to a quarter of its depth.

This file originally read the second of those as shear, on the grounds that the
99th percentile of edge strain was 1.05 against a band that does not close
until 1.6, so no edge came near its limit. **That was the wrong tail**, and
`test_sleeve.py` corrected it on 2026-12-22. A triangle's area is fixed by its
three edge lengths, so cloth cannot lose a third of its area with its edges at
rest length. It did not: two thirds of the edges here end SHORTER than the
band's floor of 0.95 allows, the shortest at 0.57. The cloth left by
compression, through a floor that is supposed to be hard, and the percentile
quoted above measures only edges that stretched, which is the tail where
nothing happened.

The stages below still earn their numbers on the pleat. What they are not is
the answer to the area, and the paragraph above is why.

What is measured here:

* that the fixture is sound: no crossing at rest, the designed pleat depth,
  and the garment clear of the body before anything runs;
* that reach is identical in every configuration, which is what makes the rest
  of the file a measurement of shape alone;
* that the default fit flattens the pleat, and that it does so by losing area
  through the band's **floor**, with the fraction of edges below it beside the
  percentile that misses them;
* that shape matching and ARAP each keep more of the pleat than the springs
  alone, and more again together;
* that none of this is needed while looseness is preserved, which names the
  control that poses the problem;
* on a denser pleat, that tightening drives the cloth through itself, and that
  self collision clears it, with the count per pass;
* **what the three stages cost**, in time and in the area they do not get
  back, written down rather than rounded off.
"""

import sys
import pathlib
import time
import numpy as np

from mathutils import Vector

ADDON_PARENT = str(pathlib.Path(__file__).resolve().parent.parent)
sys.path.insert(0, ADDON_PARENT)

from drapy.core import meshdata, pipeline, selfcol  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------ fixture

R_BODY = 0.100   # the cylinder the band goes round
R_BASE = 0.106   # the pleat's valleys, 6 mm clear of it
SEG = 6          # segments per pleat: crease, panel, crease, panel
NZ = 24          # rings along the band
H = 0.36         # its height


def tube(radius_of_k, nth, nz, z0, z1, closed):
    """A tube about the z axis, `radius_of_k` giving the radius per segment.

    Built in numpy, so the test needs no scene. The body is closed, because a
    BVH query for inside or outside needs it to be; the garment is open at top
    and bottom, because cloth is.
    """
    verts, tris, edges = [], [], set()
    for j in range(nz + 1):
        z = z0 + (z1 - z0) * j / nz
        for k in range(nth):
            th = 2.0 * np.pi * k / nth
            r = radius_of_k(k)
            verts.append([r * np.cos(th), r * np.sin(th), z])

    def idx(j, k):
        return j * nth + (k % nth)

    for j in range(nz):
        for k in range(nth):
            a, b = idx(j, k), idx(j, k + 1)
            c, d = idx(j + 1, k + 1), idx(j + 1, k)
            tris += [(a, b, c), (a, c, d)]
    if closed:
        for j, z in ((0, z0), (nz, z1)):
            centre = len(verts)
            verts.append([0.0, 0.0, z])
            for k in range(nth):
                tris.append((centre, idx(j, k + 1), idx(j, k)) if j == 0
                            else (centre, idx(j, k), idx(j, k + 1)))
    verts = np.array(verts, dtype=float)
    tris = np.array(tris, dtype=np.int32)
    for t in tris:
        for i in range(3):
            edges.add(tuple(sorted((int(t[i]), int(t[(i + 1) % 3])))))
    return verts, np.array(sorted(edges), dtype=np.int32), tris


class Band:
    """An accordion pleated band, with the measurements it knows how to make.

    The radius is a triangle wave around the tube: a valley every `SEG`
    segments, a tip halfway between, and flat panels in between the two. The
    creases are sharp on purpose. A rounded pleat would be flattened by the
    projection alone and would not say anything about the relaxation.
    """

    def __init__(self, pleats, depth):
        self.pleats, self.depth = pleats, depth
        self.nth = nth = pleats * SEG
        half = SEG // 2

        def wave(k):
            p = k % SEG
            return p / half if p <= half else (SEG - p) / half

        self.pos, self.edges, self.tris = tube(
            lambda k: R_BASE + depth * wave(k), nth, NZ, 0.0, H, False)
        self.tips = [k for k in range(nth) if k % SEG == half]
        self.valleys = [k for k in range(nth) if k % SEG == 0]
        self.rest_amp = self.amplitude(self.pos)
        self.rest_area = self.area(self.pos)

    def amplitude(self, pos):
        """Mean tip radius minus mean valley radius: how deep the pleat is.

        The two rings at each border are left out. They are free edges, they
        flare, and this is a question about the body of the band.
        """
        r = np.hypot(pos[:, 0], pos[:, 1]).reshape(NZ + 1, self.nth)[2:-2]
        return float(r[:, self.tips].mean() - r[:, self.valleys].mean())

    def area(self, pos):
        a, b, c = pos[self.tris[:, 0]], pos[self.tris[:, 1]], pos[self.tris[:, 2]]
        return float(np.linalg.norm(np.cross(b - a, c - a), axis=1).sum())

    def kept(self, pos):
        return 100.0 * self.amplitude(pos) / self.rest_amp

    def area_pct(self, pos):
        return 100.0 * self.area(pos) / self.rest_area

    def strain(self, pos):
        rest = np.linalg.norm(self.pos[self.edges[:, 0]] - self.pos[self.edges[:, 1]], axis=1)
        now = np.linalg.norm(pos[self.edges[:, 0]] - pos[self.edges[:, 1]], axis=1)
        return now / rest

    def below_floor(self, pos):
        """Percentage of edges shorter than the band's floor allows."""
        return 100.0 * float((self.strain(pos) < pipeline.FitSettings.stretch_min).mean())

    def crossings(self, pos):
        return len(selfcol.find_pairs(pos, self.tris))


def clearance(pos, bvh):
    """Signed distance from each vertex to the body, along the body's normal."""
    out = []
    for p in pos:
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), 1.0)
        if loc is not None:
            out.append(float(np.dot(p - np.array(loc), np.array(nrm))))
    return np.array(out)


def run(band, bvh, **kw):
    cfg = pipeline.FitSettings(tighten=1.0, **kw)
    t = time.perf_counter()
    pos, rep = pipeline.fit(band.pos.copy(), band.tris, band.edges, bvh, cfg)
    return pos, rep, (time.perf_counter() - t) * 1000.0


# ------------------------------------------------------------------ the tests


def main():
    body_pos, _, body_tris = tube(lambda k: R_BODY, 72, 20, -0.1, H + 0.1, True)
    bvh = meshdata.build_bvh(body_pos, body_tris)

    # 1. the fixture is sound before anything runs
    band = Band(pleats=12, depth=0.030)
    rest_clear = clearance(band.pos, bvh)
    check("the band starts outside the body",
          rest_clear.min() > 0.005,
          f"(closest {rest_clear.min() * 1000:.2f} mm)")
    check("the pleat starts at the depth it was drawn at",
          abs(band.rest_amp - band.depth) < 1e-9,
          f"({band.rest_amp * 1000:.2f} mm)")
    check("nothing crosses anything at rest", band.crossings(band.pos) == 0)

    # 2. the default fit, and what it did to the cloth
    off, off_rep, off_ms = run(band, bvh)
    off_clear = clearance(off, bvh)
    off_strain = np.percentile(band.strain(off), 99)
    print(f"\ndefault fit: pleat {band.kept(off):.1f}% of its depth, "
          f"area {band.area_pct(off):.1f}%, strain {band.strain(off).min():.3f} "
          f"to {off_strain:.3f} over the 1st to 99th percentile, "
          f"{band.below_floor(off):.1f}% of edges under the "
          f"{pipeline.FitSettings.stretch_min} floor, closest "
          f"{off_clear.min() * 1000:.2f} mm")
    check("the default fit flattens the pleat",
          band.kept(off) < 33.0,
          f"({band.kept(off):.1f}% of {band.rest_amp * 1000:.0f} mm kept)")
    check("it loses a third of the cloth doing it",
          band.area_pct(off) < 72.0,
          f"({band.area_pct(off):.1f}% of the area left)")
    check("no edge went near the band's ceiling",
          off_strain < 1.10,
          f"(99th percentile {off_strain:.3f}, the ceiling is at "
          f"{pipeline.FitSettings.stretch_max})")
    # And the correction to what that used to be taken to mean. The cloth left
    # downwards, through a floor that is meant to be hard. See the docstring.
    check("it went through the floor instead, which is where the area went",
          band.below_floor(off) > 50.0,
          f"({band.below_floor(off):.1f}% of edges under "
          f"{pipeline.FitSettings.stretch_min}, shortest "
          f"{band.strain(off).min():.3f})")

    # 3. the stages, one at a time. The whole point of this fixture is that
    #    they are compared at EQUAL REACH, so this is checked first.
    runs = {"nothing on": (off, off_rep, off_ms)}
    for name, kw in (("shape match", dict(shape_match=True)),
                     ("arap", dict(relax_method="arap")),
                     ("arap + shape match",
                      dict(relax_method="arap", shape_match=True))):
        runs[name] = run(band, bvh, **kw)

    print()
    print("  %-22s %8s %8s %9s %8s" % ("", "pleat %", "area %", "closest", "ms"))
    for name, (pos, _, ms) in runs.items():
        sd = clearance(pos, bvh)
        print("  %-22s %8.1f %8.1f %7.2f mm %8.0f"
              % (name, band.kept(pos), band.area_pct(pos), sd.min() * 1000, ms))

    reaches = [clearance(pos, bvh).min() for pos, _, _ in runs.values()]
    check("every configuration reaches the body equally",
          max(reaches) - min(reaches) < 1e-4,
          f"(spread {(max(reaches) - min(reaches)) * 1000:.4f} mm)")

    sm = runs["shape match"][0]
    ar = runs["arap"][0]
    both = runs["arap + shape match"][0]
    check("shape matching keeps more of the pleat than the springs alone",
          band.kept(sm) > band.kept(off) + 5.0,
          f"({band.kept(sm):.1f}% against {band.kept(off):.1f}%)")
    check("ARAP keeps more of the pleat than the springs alone",
          band.kept(ar) > band.kept(off) + 5.0,
          f"({band.kept(ar):.1f}% against {band.kept(off):.1f}%)")
    check("the two together keep more than either alone",
          band.kept(both) > max(band.kept(sm), band.kept(ar)),
          f"({band.kept(both):.1f}%)")
    check("the cloth that stays is cloth that was kept, not stretched",
          band.area_pct(both) > band.area_pct(off)
          and np.percentile(band.strain(both), 99) <= off_strain,
          f"(area {band.area_pct(both):.1f}% against {band.area_pct(off):.1f}%, "
          f"strain {np.percentile(band.strain(both), 99):.3f})")

    # 4. none of it is needed while looseness is preserved. This is the
    #    control that poses the problem, and it is worth knowing which one.
    loose = pipeline.FitSettings(tighten=0.0)
    loose_pos, _ = pipeline.fit(band.pos.copy(), band.tris, band.edges, bvh, loose)
    check("preserving looseness keeps the pleat on its own",
          band.kept(loose_pos) > 99.0,
          f"({band.kept(loose_pos):.1f}%)")
    loose_both = pipeline.FitSettings(tighten=0.0, relax_method="arap",
                                      shape_match=True)
    loose_on, _ = pipeline.fit(band.pos.copy(), band.tris, band.edges, bvh,
                               loose_both)
    check("so the stages have nothing to add there",
          abs(band.kept(loose_on) - band.kept(loose_pos)) < 1.0,
          f"({band.kept(loose_on):.1f}% against {band.kept(loose_pos):.1f}%)")

    # 5. a denser pleat, where tightening drives the cloth through itself
    dense = Band(pleats=24, depth=0.045)
    check("the dense band starts clean too", dense.crossings(dense.pos) == 0)
    d_off, _, d_off_ms = run(dense, bvh)
    d_one, _, _ = run(dense, bvh, self_collide=True)
    d_three, _, _ = run(dense, bvh, self_collide=True, self_iterations=3)
    d_all, _, d_all_ms = run(dense, bvh, relax_method="arap", shape_match=True,
                             self_collide=True, self_iterations=3)
    print(f"\ndense band, {dense.pleats} pleats {dense.depth * 1000:.0f} mm deep: "
          f"crossings {dense.crossings(d_off)} with nothing on, "
          f"{dense.crossings(d_one)} at one pass, {dense.crossings(d_three)} at "
          f"three, {dense.crossings(d_all)} with all three stages")
    check("tightening a dense pleat drives the cloth through itself",
          dense.crossings(d_off) > 1000,
          f"({dense.crossings(d_off)} crossings)")
    check("one pass of self collision clears most of them",
          dense.crossings(d_one) < 0.1 * dense.crossings(d_off),
          f"({dense.crossings(d_one)} left)")
    check("three passes clear nearly all",
          dense.crossings(d_three) < 0.01 * dense.crossings(d_off),
          f"({dense.crossings(d_three)} left)")
    check("the three stages together leave none",
          dense.crossings(d_all) == 0)
    check("and keep half again as much pleat",
          dense.kept(d_all) > 1.4 * dense.kept(d_off),
          f"({dense.kept(d_all):.1f}% against {dense.kept(d_off):.1f}%)")

    # 6. the cost, both kinds, written down rather than rounded off
    print(f"\ncost on the ordinary band, {len(band.pos)} vertices: "
          f"{off_ms:.0f} ms with nothing on, {runs['arap + shape match'][2]:.0f} ms "
          f"with both stages. On the dense band, {len(dense.pos)} vertices: "
          f"{d_off_ms:.0f} ms and {d_all_ms:.0f} ms.")
    # A loose bound on purpose. The figure printed above is the measurement;
    # this only catches a stage that has become an order of magnitude dearer,
    # because a check tight enough to catch 10% would fail on a busy machine.
    check("the stages do not double the cost of a fit",
          runs["arap + shape match"][2] < 2.0 * off_ms,
          f"({runs['arap + shape match'][2] / off_ms:.2f}x)")

    # The honest negative. Untangling cloth costs area, and on the dense band
    # the three stages end with LESS of it than the springs alone. The two
    # numbers are not comparable as they stand: the springs' result has 4004
    # crossings in it, so part of the area it still has is cloth lying through
    # other cloth, which is not a shape a garment can take. It is written down
    # anyway, because the next person to read this will compute it and should
    # not have to wonder whether anybody noticed.
    print(f"\nthe dense band keeps {dense.area_pct(d_all):.1f}% of its area with "
          f"the three stages against {dense.area_pct(d_off):.1f}% with none, and "
          f"the second figure includes cloth passing through cloth.")
    check("untangling the dense band costs area, and that is recorded",
          dense.area_pct(d_all) < dense.area_pct(d_off),
          f"({dense.area_pct(d_all):.1f}% against {dense.area_pct(d_off):.1f}%)")

    print("\n=== RESULT ===")
    print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL TESTS PASSED")
    print("=== END ===")


main()
