"""The flare fixture: a collar, and the feature that does not survive at all.

Third of the three reach free fixtures, after `test_pleat.py` and
`test_sleeve.py`, and the one that settles what the pleat was really saying.

The pleat found that overlapping shape matching and ARAP keep a crease the
springs flatten, by half again. The sleeve, a plain tube with no feature
anywhere on it, found that the same stages gain less than a point of area: no
local feature, nothing to grip, no win. So the question left over is whether
the pleat's gain needs a *crease* specifically, or whether any feature will do.

A collar answers it. The garment is a cone flaring from 65 mm at the neck to
120 mm at the top, over a 60 mm neck, with a **free edge** where the flare is.
That is a feature, and a large one, but it is a smooth feature rather than a
sharp one: there is no crease anywhere, just a steady opening out. If what the
stages need is local shape of any kind, this is where they collect.

They do not. The stages gain under two points of area, as on the tube, and the
flare itself **dies in every configuration**: 120 mm of rest radius ends near
67 mm, which is the neck. Not one configuration keeps the thing the garment was
shaped to have.

And the area finding reproduces a third time, on a third shape. The collar
keeps about two thirds of its cloth, and it is the clearest of the three about
**where the cloth goes**: 90% of its edges end shorter than the band's floor of
0.95 allows, the shortest at 0.55, while the 99th percentile of stretch is
1.007. See `test_sleeve.py` for the correction that figure forced, which is
that the area leaves by compression and not by shear, and that the percentile
the pleat quoted measures the tail where nothing happened.

The file ends by answering the objection that covers all three fixtures, that
the cloth loses area because a coarse mesh has no freedom to do anything else.
The same 936 vertices distributed the other way round, 36 segments around and
25 rings along, stretch to 1.42 at the 99th percentile, well inside the band,
and land on the same area and the same flare. The freedom to stretch is there,
taking it changes nothing, and the floor goes on being crossed either way.

What is measured here:

* that the fixture is sound: the designed flare, clear of the neck, nothing
  crossing anything at rest;
* that reach is the same in every configuration, so the rest is about shape;
* that the default fit loses a third of the area, and that it goes through the
  band's **floor**, nine edges in ten of them, while the ceiling is untouched;
* that the flare does not survive, in any configuration, and how far short
  each one lands;
* that the three stages gain almost nothing, which together with the sleeve is
  the evidence that the pleat's win needs a crease and the defaults should not
  change on it;
* and that a finer mesh with the freedom to stretch instead does not keep the
  area either, which is the objection to all three fixtures answered.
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

R_NECK = 0.060    # the neck the collar sits on
R_BOTTOM = 0.065  # the collar at the neck, 5 mm clear
R_TOP = 0.120     # and at its free edge, flared
NTH = 72          # segments around
NZ = 12           # rings along, so 936 vertices
H = 0.12          # its height


def cone(radius_of_j, nth, nz, z0, z1, closed):
    """A surface of revolution about the z axis, radius given per ring.

    The pleat's helper varies the radius around the tube, because a pleat is a
    feature in that direction. A flare is a feature along the other one, so
    this takes the radius as a function of the ring instead.
    """
    verts, tris, edges = [], [], set()
    for j in range(nz + 1):
        z = z0 + (z1 - z0) * j / nz
        r = radius_of_j(j / nz)
        for k in range(nth):
            th = 2.0 * np.pi * k / nth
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


class Collar:
    """A flaring cone, with the measurements it knows how to make.

    `nth` and `nz` are arguments because the second half of this file needs a
    second collar: the same 936 vertices distributed the other way round, to
    show that the area loss is not the mesh being unable to stretch.

    The measurement that matters is the radius of the top ring: that ring is a
    free edge, it is where the flare lives, and it is the one thing a garment
    shaped like this is shaped for.
    """

    def __init__(self, nth=NTH, nz=NZ):
        self.nth, self.nz = nth, nz
        self.pos, self.edges, self.tris = cone(
            lambda t: R_BOTTOM + (R_TOP - R_BOTTOM) * t, nth, nz, 0.0, H, False)
        self.top = list(range(nz * nth, (nz + 1) * nth))
        self.rest_area = self.area(self.pos)
        self.rest_flare = self.flare(self.pos)

    def flare(self, pos):
        """Mean radius of the free top ring, in metres."""
        p = pos[self.top]
        return float(np.hypot(p[:, 0], p[:, 1]).mean())

    def area(self, pos):
        a, b, c = pos[self.tris[:, 0]], pos[self.tris[:, 1]], pos[self.tris[:, 2]]
        return float(np.linalg.norm(np.cross(b - a, c - a), axis=1).sum())

    def area_pct(self, pos):
        return 100.0 * self.area(pos) / self.rest_area

    def strain(self, pos):
        rest = np.linalg.norm(self.pos[self.edges[:, 0]] - self.pos[self.edges[:, 1]], axis=1)
        now = np.linalg.norm(pos[self.edges[:, 0]] - pos[self.edges[:, 1]], axis=1)
        return now / rest

    def below_floor(self, pos):
        """Percentage of edges shorter than the band's floor allows.

        The figure the whole file used to rest on was the 99th percentile of
        strain, which only looks at edges that **stretched**. Cloth that loses
        area under tightening is cloth that got SHORTER, and that is the tail
        the 99th percentile cannot see.
        """
        floor = pipeline.FitSettings.stretch_min
        return 100.0 * float((self.strain(pos) < floor).mean())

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


def run(collar, bvh, **kw):
    cfg = pipeline.FitSettings(tighten=1.0, **kw)
    t = time.perf_counter()
    pos, rep = pipeline.fit(collar.pos.copy(), collar.tris, collar.edges, bvh, cfg)
    return pos, rep, (time.perf_counter() - t) * 1000.0


# ------------------------------------------------------------------ the tests


def main():
    neck_pos, _, neck_tris = cone(lambda t: R_NECK, 48, 20, -0.1, H + 0.1, True)
    bvh = meshdata.build_bvh(neck_pos, neck_tris)

    # 1. the fixture is sound, and has the flare it was drawn with
    collar = Collar()
    rest_clear = clearance(collar.pos, bvh)
    check("the collar is 936 vertices", len(collar.pos) == 936,
          f"({len(collar.pos)})")
    check("it starts with the flare it was drawn at",
          abs(collar.rest_flare - R_TOP) < 1e-9,
          f"({collar.rest_flare * 1000:.1f} mm at the free edge)")
    check("it starts outside the neck",
          rest_clear.min() > 0.004,
          f"(closest {rest_clear.min() * 1000:.2f} mm)")
    check("nothing crosses anything at rest", collar.crossings(collar.pos) == 0)

    # 2. the default fit, and what it did to the cloth
    off, _, off_ms = run(collar, bvh)
    off_clear = clearance(off, bvh)
    off_strain = np.percentile(collar.strain(off), 99)
    print(f"\ndefault fit: area {collar.area_pct(off):.1f}%, flare "
          f"{collar.flare(off) * 1000:.1f} mm of {R_TOP * 1000:.0f}, strain "
          f"{collar.strain(off).min():.3f} to {off_strain:.3f} over the 1st to "
          f"99th percentile, {collar.below_floor(off):.1f}% of edges under the "
          f"{pipeline.FitSettings.stretch_min} floor, closest "
          f"{off_clear.min() * 1000:.2f} mm")
    check("the default fit loses a third of the cloth",
          collar.area_pct(off) < 70.0,
          f"({collar.area_pct(off):.1f}% of the area left)")
    check("not one edge stretched by a measurable amount",
          off_strain < 1.02,
          f"(99th percentile {off_strain:.3f}, the band runs "
          f"{pipeline.FitSettings.stretch_min} to "
          f"{pipeline.FitSettings.stretch_max})")
    check("nine edges in ten end under the band's floor instead",
          collar.below_floor(off) > 85.0,
          f"({collar.below_floor(off):.1f}% under "
          f"{pipeline.FitSettings.stretch_min}, shortest "
          f"{collar.strain(off).min():.3f})")

    # 3. the stages, one at a time, at equal reach
    runs = {"nothing on": (off, None, off_ms)}
    for name, kw in (("shape match", dict(shape_match=True)),
                     ("arap", dict(relax_method="arap")),
                     ("arap + shape match",
                      dict(relax_method="arap", shape_match=True)),
                     ("all three",
                      dict(relax_method="arap", shape_match=True,
                           self_collide=True, self_iterations=3))):
        runs[name] = run(collar, bvh, **kw)

    print()
    print("  %-22s %8s %8s %8s %9s %6s"
          % ("", "area %", "flare", "strain", "closest", "ms"))
    for name, (pos, _, ms) in runs.items():
        sd = clearance(pos, bvh)
        print("  %-22s %8.1f %6.1f mm %8.3f %7.2f mm %6.0f"
              % (name, collar.area_pct(pos), collar.flare(pos) * 1000,
                 np.percentile(collar.strain(pos), 99), sd.min() * 1000, ms))

    reaches = [clearance(pos, bvh).min() for pos, _, _ in runs.values()]
    spread = (max(reaches) - min(reaches)) * 1000.0
    check("every configuration reaches the neck equally",
          spread < 1.0,
          f"(spread {spread:.2f} mm)")

    # 4. the flare does not survive anywhere. This is the measurement the
    #    fixture was built for: a smooth feature, and no configuration keeps it.
    worst = max(collar.flare(pos) for pos, _, _ in runs.values())
    print(f"\nthe best configuration ends with a {worst * 1000:.1f} mm free "
          f"edge against {R_TOP * 1000:.0f} mm at rest, on a "
          f"{R_NECK * 1000:.0f} mm neck: the flare collapses onto the body "
          f"whatever is switched on.")
    check("the flare dies in every configuration",
          worst < 0.5 * (R_NECK + R_TOP),
          f"(best {worst * 1000:.1f} mm, rest {R_TOP * 1000:.0f} mm)")
    check("and it collapses nearly to the neck",
          worst < R_NECK * 1.25,
          f"({worst * 1000:.1f} mm against a {R_NECK * 1000:.0f} mm neck)")

    # 5. the verdict, the sleeve's verdict again on a different feature. A
    #    smooth feature is not enough: the pleat's win needed a crease.
    best = max(collar.area_pct(pos) for pos, _, _ in runs.values())
    gain = best - collar.area_pct(off)
    print(f"the best configuration keeps {best:.1f}% of the area against "
          f"{collar.area_pct(off):.1f}% with nothing on: a gain of {gain:.1f} "
          f"points. On the sleeve it was under one, on the pleat it was half "
          f"the pleat again.")
    check("the stages gain almost nothing on a smooth feature either",
          gain < 2.5,
          f"({gain:.1f} points of area)")
    check("they do not lose anything either",
          gain >= 0.0,
          f"({gain:.1f} points)")

    # 6. and none of it is cloth lying through cloth
    for name, (pos, _, _) in runs.items():
        check(f"nothing crosses itself: {name}", collar.crossings(pos) == 0,
              f"({collar.crossings(pos)} crossings)")

    # 7. the same collar, the same 936 vertices, distributed the other way
    #    round: 36 segments around and 25 rings along instead of 72 and 12.
    #    This is here to answer the obvious objection to all three fixtures,
    #    that the cloth loses area because a coarse mesh has no freedom to do
    #    anything else. The fine collar has the freedom and uses it: the 99th
    #    percentile of edge strain goes past 1.4, well inside the band, and the
    #    area and the flare come out in the same place anyway. Stretching the
    #    edges is not how the cloth keeps its area, because the area is not
    #    leaving through the edges.
    fine = Collar(nth=36, nz=25)
    fine_off, _, _ = run(fine, bvh)
    fine_strain = np.percentile(fine.strain(fine_off), 99)
    print(f"\nthe same 936 vertices, 36 around and 25 along instead of 72 and "
          f"12: area {fine.area_pct(fine_off):.1f}%, flare "
          f"{fine.flare(fine_off) * 1000:.1f} mm, 99th percentile strain "
          f"{fine_strain:.3f}.")
    check("the fine collar stretches its edges where the coarse one does not",
          fine_strain > 1.2,
          f"(99th percentile {fine_strain:.3f} against {off_strain:.3f})")
    check("and crosses the floor just the same",
          fine.below_floor(fine_off) > 50.0,
          f"({fine.below_floor(fine_off):.1f}% under "
          f"{pipeline.FitSettings.stretch_min})")
    check("and loses the same area regardless",
          abs(fine.area_pct(fine_off) - collar.area_pct(off)) < 5.0,
          f"({fine.area_pct(fine_off):.1f}% against "
          f"{collar.area_pct(off):.1f}%)")
    check("and the same flare",
          abs(fine.flare(fine_off) - collar.flare(off)) < 0.005,
          f"({fine.flare(fine_off) * 1000:.1f} mm against "
          f"{collar.flare(off) * 1000:.1f} mm)")

    # 8. the finding, on its third shape. See HANDOFF.md, "The open question":
    #    nothing in the tree fixes this yet, and the fix belongs in relax.py.
    print(f"\na third of the garment left through the band's floor, "
          f"{collar.below_floor(off):.1f}% of the edges crossing it, with the "
          f"99th percentile of stretch at {off_strain:.3f}. Third shape, third "
          f"time, and the floor is the one being crossed every time.")
    check("the area goes missing through the floor, not the ceiling",
          collar.area_pct(off) < 70.0 and off_strain < 1.02
          and collar.below_floor(off) > 85.0,
          f"(area {collar.area_pct(off):.1f}%, stretch {off_strain:.3f}, "
          f"{collar.below_floor(off):.1f}% under the floor)")

    print("\n=== RESULT ===")
    print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL TESTS PASSED")
    print("=== END ===")


main()
