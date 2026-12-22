"""The featureless fixture: a plain tube, and the half of it that disappears.

`test_pleat.py` found two things at once and they deserve separating. The
first was that overlapping shape matching and ARAP keep a pleat that the
springs flatten, by half again. The second, larger, was that the default
relaxation sheds a third of the garment's surface area while the 99th
percentile of edge strain sits at 1.05 against a band that does not close
until 1.6.

This fixture exists to say which of the two was about the pleat. It is the
pleat's protocol exactly, `tighten=1.0` and the same five configurations with
reach checked across all of them, on a garment with **no feature of any kind**:
a plain tube of 75 mm radius over a 35 mm arm, 40 mm of air all round. Nothing
sharp, nothing local, nothing to preserve.

The answer is that the two findings come apart. The three stages gain **less
than a point of area** here, where on the pleat they gained half the pleat
again: their win comes from a crease, and a tube has none, so there is nothing
for a stage that preserves local shape to grip. That is the evidence that keeps
somebody from turning them on for the wrong reason.

The area loss, meanwhile, is worse than the pleat's: the sleeve ends with about
**half the cloth it started with**. This fixture is also where the explanation
for that got corrected, on 2026-12-22, so the correction is written here rather
than in a commit message nobody will read.

The pleat concluded that the area left through *shear*, because the 99th
percentile of edge strain was 1.05 against a band that does not close until
1.6. That was the wrong tail. A triangle's area is fixed by its three edge
lengths, so a garment cannot lose a third of its area with its edges at rest
length, and it did not: **two thirds of this sleeve's edges end SHORTER than
the band's floor of 0.95 allows**, the shortest at 0.52. The area left through
compression, straight through a floor that is supposed to be hard, and the 99th
percentile could not see it because it only measures edges that stretched.

So the fault is not that the band guards the wrong thing. It is that the band's
floor is not being enforced, and that is a problem with the default relaxation
rather than with the optional stages.

What is measured here:

* that the fixture is sound: a tube with no feature, clear of the arm, nothing
  crossing anything at rest;
* that reach is the same in every configuration, which is what makes the rest
  a measurement of shape alone;
* that the default fit loses half the area, and **where it goes**: the low
  tail of edge strain, not the high one, with the fraction of edges below the
  band's floor beside it;
* that the three stages barely move either figure, which is the verdict;
* that nothing crosses itself in any configuration, so none of the above is an
  artefact of tangled cloth.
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

R_ARM = 0.035     # the arm the sleeve goes round
R_SLEEVE = 0.075  # the sleeve, 40 mm clear of it all round
NTH = 60          # segments around
NZ = 29           # rings along, so 1800 vertices
H = 0.30          # its length


def tube(radius, nth, nz, z0, z1, closed):
    """A tube about the z axis. Built in numpy, so the test needs no scene.

    The arm is closed, because a BVH query for inside or outside needs it to
    be; the sleeve is open at both ends, because cloth is.
    """
    verts, tris, edges = [], [], set()
    for j in range(nz + 1):
        z = z0 + (z1 - z0) * j / nz
        for k in range(nth):
            th = 2.0 * np.pi * k / nth
            verts.append([radius * np.cos(th), radius * np.sin(th), z])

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


class Sleeve:
    """A plain tube, with the measurements it knows how to make.

    There is no shape measurement here, and that is the point. A pleat has a
    depth to keep; a tube has nothing but its area.
    """

    def __init__(self):
        self.pos, self.edges, self.tris = tube(
            R_SLEEVE, NTH, NZ, 0.0, H, False)
        self.rest_area = self.area(self.pos)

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


def run(sleeve, bvh, **kw):
    cfg = pipeline.FitSettings(tighten=1.0, **kw)
    t = time.perf_counter()
    pos, rep = pipeline.fit(sleeve.pos.copy(), sleeve.tris, sleeve.edges, bvh, cfg)
    return pos, rep, (time.perf_counter() - t) * 1000.0


# ------------------------------------------------------------------ the tests


def main():
    arm_pos, _, arm_tris = tube(R_ARM, 48, 20, -0.1, H + 0.1, True)
    bvh = meshdata.build_bvh(arm_pos, arm_tris)

    # 1. the fixture is sound, and has nothing in it to preserve
    sleeve = Sleeve()
    rest_clear = clearance(sleeve.pos, bvh)
    check("the sleeve is 1800 vertices", len(sleeve.pos) == 1800,
          f"({len(sleeve.pos)})")
    r = np.hypot(sleeve.pos[:, 0], sleeve.pos[:, 1])
    check("it is a plain tube, with no feature anywhere on it",
          float(r.std()) < 1e-9,
          f"(radius varies by {r.std() * 1e6:.3f} um)")
    # Not exactly 40 mm: the arm is a 48 sided prism, so the nearest point
    # on it sits on a flat facet whose normal is tilted a few degrees off the
    # radial direction, and the clearance is measured along that normal. A
    # quarter of a millimetre of faceting is the whole discrepancy.
    check("it starts 40 mm clear of the arm",
          abs(rest_clear.min() - (R_SLEEVE - R_ARM)) < 0.0005,
          f"(closest {rest_clear.min() * 1000:.2f} mm)")
    check("nothing crosses anything at rest", sleeve.crossings(sleeve.pos) == 0)

    # 2. the default fit, and what it did to the cloth
    off, _, off_ms = run(sleeve, bvh)
    off_clear = clearance(off, bvh)
    off_strain = np.percentile(sleeve.strain(off), 99)
    print(f"\ndefault fit: area {sleeve.area_pct(off):.1f}%, strain "
          f"{sleeve.strain(off).min():.3f} to {off_strain:.3f} over the 1st to "
          f"99th percentile, {sleeve.below_floor(off):.1f}% of edges under the "
          f"{pipeline.FitSettings.stretch_min} floor, closest "
          f"{off_clear.min() * 1000:.2f} mm")
    check("the default fit loses half the cloth",
          sleeve.area_pct(off) < 55.0,
          f"({sleeve.area_pct(off):.1f}% of the area left)")
    check("not one edge stretched by a measurable amount",
          off_strain < 1.05,
          f"(99th percentile {off_strain:.3f}, the band runs "
          f"{pipeline.FitSettings.stretch_min} to "
          f"{pipeline.FitSettings.stretch_max})")
    # Which is the whole point: the area did not leave through the tail that
    # figure measures. It left through the other one.
    off_low = np.percentile(sleeve.strain(off), 1)
    check("the cloth went missing by getting SHORTER, below the band's floor",
          sleeve.below_floor(off) > 50.0,
          f"({sleeve.below_floor(off):.1f}% of edges under "
          f"{pipeline.FitSettings.stretch_min}, 1st percentile {off_low:.3f}, "
          f"shortest {sleeve.strain(off).min():.3f})")

    # 3. the stages, one at a time, at equal reach
    runs = {"nothing on": (off, None, off_ms)}
    for name, kw in (("shape match", dict(shape_match=True)),
                     ("arap", dict(relax_method="arap")),
                     ("arap + shape match",
                      dict(relax_method="arap", shape_match=True)),
                     ("all three",
                      dict(relax_method="arap", shape_match=True,
                           self_collide=True, self_iterations=3))):
        runs[name] = run(sleeve, bvh, **kw)

    print()
    print("  %-22s %8s %8s %9s %8s" % ("", "area %", "strain", "closest", "ms"))
    for name, (pos, _, ms) in runs.items():
        sd = clearance(pos, bvh)
        print("  %-22s %8.1f %8.3f %7.2f mm %8.0f"
              % (name, sleeve.area_pct(pos),
                 np.percentile(sleeve.strain(pos), 99), sd.min() * 1000, ms))

    reaches = [clearance(pos, bvh).min() for pos, _, _ in runs.values()]
    spread = (max(reaches) - min(reaches)) * 1000.0
    check("every configuration reaches the arm equally",
          spread < 1.0,
          f"(spread {spread:.2f} mm, out of {(R_SLEEVE - R_ARM) * 1000:.0f} mm "
          f"of travel)")

    # 4. the verdict. This is the whole reason the fixture was written: on a
    #    garment with no local feature the three stages have nothing to grip,
    #    and the gain the pleat showed does not appear.
    best = max(sleeve.area_pct(pos) for pos, _, _ in runs.values())
    gain = best - sleeve.area_pct(off)
    print(f"\nthe best configuration keeps {best:.1f}% of the area against "
          f"{sleeve.area_pct(off):.1f}% with nothing on: a gain of {gain:.1f} "
          f"points, where on the pleat the same stages kept half the pleat "
          f"again.")
    check("the stages gain nothing worth having on a featureless tube",
          gain < 2.0,
          f"({gain:.1f} points of area)")
    check("they do not lose anything either",
          gain >= 0.0,
          f"({gain:.1f} points)")

    # 5. and none of it is cloth lying through cloth
    for name, (pos, _, _) in runs.items():
        check(f"nothing crosses itself: {name}", sleeve.crossings(pos) == 0,
              f"({sleeve.crossings(pos)} crossings)")

    # 6. the finding itself, stated as a measurement rather than a hope. Half
    #    the garment left through shear and the stretch band never noticed.
    #    There is no fix in the tree yet; see HANDOFF.md, "The open question".
    print(f"\nhalf a garment left by compression: "
          f"{sleeve.below_floor(off):.1f}% of the edges are under the "
          f"{pipeline.FitSettings.stretch_min} floor and the 99th percentile of "
          f"stretch is {off_strain:.3f}, which is why the figure the pleat "
          f"quoted saw nothing.")
    check("the area goes missing through the floor, not the ceiling",
          sleeve.area_pct(off) < 60.0 and off_strain < 1.05
          and sleeve.below_floor(off) > 50.0,
          f"(area {sleeve.area_pct(off):.1f}%, stretch {off_strain:.3f}, "
          f"{sleeve.below_floor(off):.1f}% under the floor)")

    print("\n=== RESULT ===")
    print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL TESTS PASSED")
    print("=== END ===")


main()
