"""The area fixture, on a body that has relief to follow.

`test_pleat.py`, `test_sleeve.py` and `test_collar.py` all measure a garment
losing a third to a half of its surface area under tightening, and between them
they diagnosed it: the cloth leaves by **compression**, with two thirds to nine
tenths of the edges ending shorter than the band's 0.95 floor allows, held
there by a bend constraint that goes in undivided while the stretch correction
is divided by valence. See `docs/development.md`, "The diagnosis was wrong".

All three bodies in those fixtures are cylinders. That is the hole this one
fills, and it is not a small one: **the bend constraint exists to stop a
garment shrink-wrapping flat onto relief**, so a fixture with no relief cannot
be asked what losing the bend costs. A cylinder will happily report that the
bend is worth nothing, because on a cylinder it is.

So the body here is a cylinder with a Gaussian swelling, 50 mm of radius rising
to 75 mm at the peak, and the garment is a plain tube of 90 mm, clear
everywhere and 15 mm clear over the peak. Reach is free in the same sense as
the other three, and it is checked.

What is measured here:

* that the fixture is sound: clear of the body at rest, including over the
  peak, and nothing crossing anything;
* that the area loss reproduces **on a body with relief**, through the floor
  again and not the ceiling, which is the fourth shape to say so;
* that the garment follows the swelling rather than bridging over it, which is
  what makes the next measurement mean anything;
* **what the two candidate changes do here**, bend stiffness at 0 and the
  relaxation given 12 iterations instead of 4, together and apart: the area
  they keep, the reach, whether the cloth is still on the relief, and whether
  it has gone through itself.

A third configuration is in the table, `bend_by_valence`, which divides the
bend correction by valence instead of dropping it. That is the asymmetry the
diagnosis names and it looks like the sensible middle. It is not: it buys no
cloth anywhere and it halves what shape survives on the pleat. The row is here
so that the next person to think of it can stop thinking about it.

**The answer is most of the way to no, and that is what this file was for.**
On the three cylinders the same two changes were worth 13, 30 and 16 points of
area. Here they are worth **under two**, and they put one triangle through
another where the default puts none. What they do keep is the reach: the
combination ends at exactly 2.00 mm, which is the depenetration margin and the
closest the solver will put cloth to a body, where the default leaves it
3.8 mm out. So relief is most of what the bend constraint was
holding, the cylinders could not have shown that, and the case for changing
`bend_stiffness` by default is now a case for a 1.9 point gain against a
crossing.

Nothing in the tree is changed by this file. It is the measurement that has to
come before a change, and it is written down so that the next person arguing
about `bend_stiffness` argues against numbers.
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

R_BODY = 0.050     # the cylinder
BULGE = 0.025      # how far it swells, so 75 mm at the peak
BULGE_WIDTH = 6.0  # the Gaussian's reciprocal width, in units of the height
R_SHELL = 0.090    # the garment, 15 mm clear over the peak
NTH = 60
NZ = 24            # 1500 vertices
H = 0.30


def body_radius(t):
    """The swelling, as a function of height from 0 at the base to 1 at the top."""
    return R_BODY + BULGE * np.exp(-((t - 0.5) * BULGE_WIDTH) ** 2)


def surf(radius_of, nth, nz, z0, z1, closed):
    """A surface of revolution about the z axis, radius per ring.

    The body is closed, because a BVH query for inside or outside needs it to
    be; the garment is open at both ends, because cloth is.
    """
    verts, tris, edges = [], [], set()
    for j in range(nz + 1):
        z = z0 + (z1 - z0) * j / nz
        r = radius_of(j / nz)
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


class Shell:
    """The garment, with the measurements it knows how to make."""

    def __init__(self):
        self.pos, self.edges, self.tris = surf(
            lambda t: R_SHELL, NTH, NZ, 0.0, H, False)
        # The rings over the swelling's peak, which is the relief the garment
        # has to follow. Two rings either side of the middle.
        mid = NZ // 2
        self.peak = [j * NTH + k for j in range(mid - 2, mid + 3)
                     for k in range(NTH)]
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


def run(shell, bvh, **kw):
    cfg = pipeline.FitSettings(tighten=1.0, **kw)
    t = time.perf_counter()
    pos, _ = pipeline.fit(shell.pos.copy(), shell.tris, shell.edges, bvh, cfg)
    return pos, (time.perf_counter() - t) * 1000.0


# ------------------------------------------------------------------ the tests


def main():
    body_pos, _, body_tris = surf(body_radius, 48, 40, -0.1, H + 0.1, True)
    bvh = meshdata.build_bvh(body_pos, body_tris)
    shell = Shell()

    # 1. the fixture is sound, and the relief is really there
    rest_clear = clearance(shell.pos, bvh)
    peak_rest = rest_clear[shell.peak]
    check("the garment is 1500 vertices", len(shell.pos) == 1500,
          f"({len(shell.pos)})")
    check("the body swells to 75 mm at the peak",
          abs(body_radius(0.5) - (R_BODY + BULGE)) < 1e-12,
          f"({body_radius(0.5) * 1000:.1f} mm against "
          f"{body_radius(0.0) * 1000:.1f} at the ends)")
    check("the garment starts clear of the body everywhere",
          rest_clear.min() > 0.010,
          f"(closest {rest_clear.min() * 1000:.2f} mm, over the peak "
          f"{peak_rest.mean() * 1000:.2f} mm)")
    check("nothing crosses anything at rest", shell.crossings(shell.pos) == 0)

    # 2. the area loss, on a body with relief: the fourth shape to say it, and
    #    the first that is not a plain cylinder underneath.
    off, off_ms = run(shell, bvh)
    off_clear = clearance(off, bvh)
    off_strain = shell.strain(off)
    p99 = np.percentile(off_strain, 99)
    print(f"\ndefault fit: area {shell.area_pct(off):.1f}%, strain "
          f"{off_strain.min():.3f} to {p99:.3f} over the 1st to 99th "
          f"percentile, {shell.below_floor(off):.1f}% of edges under the "
          f"{pipeline.FitSettings.stretch_min} floor, closest "
          f"{off_clear.min() * 1000:.2f} mm")
    check("the area loss reproduces on a body with relief",
          shell.area_pct(off) < 80.0,
          f"({shell.area_pct(off):.1f}% of the area left)")
    check("through the floor again, not the ceiling",
          shell.below_floor(off) > 50.0 and p99 < 1.10,
          f"({shell.below_floor(off):.1f}% under the floor, 99th percentile of "
          f"stretch {p99:.3f})")

    # 3. the garment follows the swelling instead of bridging over it. Without
    #    this the next measurement would be meaningless: a garment that never
    #    touched the relief cannot be asked whether it left it.
    peak_now = clearance(off, bvh)[shell.peak]
    check("the garment comes down onto the swelling",
          peak_now.mean() < 0.4 * peak_rest.mean(),
          f"(over the peak {peak_now.mean() * 1000:.2f} mm against "
          f"{peak_rest.mean() * 1000:.2f} mm at rest)")
    check("and does not go into it",
          off_clear.min() > -1e-9,
          f"(deepest {min(0.0, off_clear.min()) * 1000:.3f} mm)")

    # 4. the two candidate changes, together and apart. The last two columns
    #    are what decides whether the defaults can move: `peak` says whether
    #    the cloth is still on the relief, `into` whether it has gone through
    #    it. Area bought by either is not area worth having.
    runs = {"default": (off, off_ms)}
    for name, kw in (("bend 0", dict(bend_stiffness=0.0)),
                     ("12 iterations", dict(relax_iterations=12)),
                     ("bend 0, 12 iterations",
                      dict(bend_stiffness=0.0, relax_iterations=12)),
                     ("bend by valence", dict(bend_by_valence=True)),
                     ("bend mean free", dict(bend_mean_free=True)),
                     ("bend mean free, 12 it",
                      dict(bend_mean_free=True, relax_iterations=12)),
                     ("stretch x3", dict(stretch_passes=3)),
                     ("stretch x6", dict(stretch_passes=6))):
        runs[name] = run(shell, bvh, **kw)

    print()
    print("  %-24s %7s %7s %7s %9s %8s %7s"
          % ("", "area%", "min s", "floor%", "closest", "peak", "ms"))
    for name, (pos, ms) in runs.items():
        cl = clearance(pos, bvh)
        print("  %-24s %7.1f %7.3f %6.1f%% %6.2f mm %5.2f mm %7.0f"
              % (name, shell.area_pct(pos), shell.strain(pos).min(),
                 shell.below_floor(pos), cl.min() * 1000,
                 cl[shell.peak].mean() * 1000, ms))

    both = runs["bend 0, 12 iterations"][0]
    both_clear = clearance(both, bvh)
    gain = shell.area_pct(both) - shell.area_pct(off)

    # The verdict, and it is not the one the cylinders promised. On the pleat,
    # the sleeve and the collar the same two changes were worth 13, 30 and 16
    # points of area. Here they are worth under two. Relief is most of what
    # the bend constraint was holding, and a garment on relief keeps its cloth
    # for reasons the cylinders could not show.
    check("the two changes together keep a little more of the cloth",
          gain > 0.5,
          f"({shell.area_pct(both):.1f}% against {shell.area_pct(off):.1f}%, "
          f"{gain:+.1f} points)")
    check("but nothing like what they were worth on the cylinders",
          gain < 5.0,
          f"({gain:+.1f} points here against +13, +30 and +16 on the pleat, "
          f"the sleeve and the collar)")
    check("without letting the body through",
          both_clear.min() > -1e-9,
          f"(deepest {min(0.0, both_clear.min()) * 1000:.3f} mm)")
    check("and without leaving the relief",
          both_clear[shell.peak].mean() < 0.5 * peak_rest.mean(),
          f"(over the peak {both_clear[shell.peak].mean() * 1000:.2f} mm "
          f"against {peak_rest.mean() * 1000:.2f} mm at rest)")
    check("it does reach the clearance it was asked for, where the default "
          "does not",
          both_clear.min() < off_clear.min(),
          f"({both_clear.min() * 1000:.2f} mm against "
          f"{off_clear.min() * 1000:.2f} mm, with the depenetration margin at "
          f"{pipeline.FitSettings.depen_margin * 1000:.0f} mm)")

    # The negative, and it is the first one these four fixtures have produced.
    # Dropping the bend puts cloth through cloth where the default had none.
    # One crossing is not a catastrophe and it is not nothing either: self
    # collision would clear it, but self collision is off by default too, so
    # as it stands this change trades a crossing for two points of area.
    check("the default puts no cloth through cloth", shell.crossings(off) == 0,
          f"({shell.crossings(off)})")
    check("dropping the bend costs a crossing, and that is recorded",
          shell.crossings(both) > 0,
          f"({shell.crossings(both)} crossing(s) against "
          f"{shell.crossings(off)} at the defaults)")
    cleared, _ = run(shell, bvh, bend_stiffness=0.0, relax_iterations=12,
                     self_collide=True, self_iterations=3)
    check("which self collision clears, at the cost of being switched on too",
          shell.crossings(cleared) == 0,
          f"({shell.crossings(cleared)}, area {shell.area_pct(cleared):.1f}%)")

    # 5. the third answer, which looked like the sensible middle and is not.
    #    Dividing the bend correction by valence is the asymmetry the
    #    diagnosis names, so somebody will think of it; this is the row that
    #    says what it does. See `relax.bend_by_valence` for the rest of the
    #    numbers, including the pleat it halves.
    val = runs["bend by valence"][0]
    check("dividing the bend by valence buys no cloth here either",
          abs(shell.area_pct(val) - shell.area_pct(off)) < 1.0,
          f"({shell.area_pct(val):.1f}% against {shell.area_pct(off):.1f}%)")

    # 6. the cost of the twelve iterations, since the relaxation is the stage
    #    being tripled and somebody will ask.
    print(f"\ncost: {off_ms:.0f} ms at the defaults against "
          f"{runs['bend 0, 12 iterations'][1]:.0f} ms with the relaxation "
          f"tripled, on {len(shell.pos)} vertices.")
    check("tripling the relaxation does not triple the fit",
          runs["bend 0, 12 iterations"][1] < 2.5 * off_ms,
          f"({runs['bend 0, 12 iterations'][1] / off_ms:.2f}x)")

    print("\n=== RESULT ===")
    print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL TESTS PASSED")
    print("=== END ===")


main()
