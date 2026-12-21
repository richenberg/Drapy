"""The pull brush: the solver runs on a patch, and only on that patch.

The brush exists because the user asked to drag a sleeve or a hem into place
by hand after the automatic fit has done the rest. That makes two promises the
rest of the addon never had to make:

* the rest of the garment does not move, not by a floating point epsilon,
  because the user has already placed it and a stroke on the cuff that nudges
  the collar is worse than no brush at all;
* a stroke is cheap enough to run while the mouse is moving, which means the
  cost has to follow the size of the patch and not the size of the mesh.

Both are measured here, on a sphere inside a sphere, with no interface and no
modal operator: everything the brush does lives in `drapy.core.brush` as plain
numpy, so it runs under `--background`.

Since 2026-12-21 there is a third: a stroke relaxes the way the fit does,
springs or ARAP, because a piece with one of each in it has two different
clearances and the seam shows.
"""

import sys
import time

import bpy
import numpy as np

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402,F401
from drapy import ops  # noqa: E402
from drapy.core import brush, meshdata, project  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------ fixture


def build(body_rings=48, garment_rings=64):
    """A body sphere with a slightly larger garment sphere around it."""
    bpy.ops.wm.read_factory_settings(use_empty=True)

    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=body_rings * 2, ring_count=body_rings, radius=0.40
    )
    body = bpy.context.active_object
    body.name = "Body"

    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=garment_rings * 2, ring_count=garment_rings, radius=0.44
    )
    garment = bpy.context.active_object
    garment.name = "Garment"
    return body, garment


def arrays(body, garment):
    bverts = meshdata.read_vertices(body.data)
    btris = meshdata.read_triangles(body.data)
    bvh = meshdata.build_bvh(bverts, btris)

    pos = meshdata.read_vertices(garment.data)
    tris = meshdata.read_triangles(garment.data)
    edges = meshdata.read_edges(garment.data)
    topo = meshdata.Topology(len(pos), edges)
    return bvh, pos, tris, edges, topo


body, garment = build()
bvh, POS, TRIS, EDGES, TOPO = arrays(body, garment)
REST = POS.copy()

#: On the equator, facing -Y, which is open space in every direction.
CENTER = np.array([0.0, -0.44, 0.0])
SET = brush.BrushSettings()

print(f"  mesh: body={len(body.data.vertices)} garment={len(POS)}")


# ------------------------------------------------------------------- falloff

w = brush.brush_weights(POS, CENTER, SET.radius)
d = np.linalg.norm(POS - CENTER, axis=1)

check("falloff is zero outside the radius", float(w[d > SET.radius].max(initial=0.0)) == 0.0)
check("falloff reaches the full weight at the centre", float(w.max()) > 0.95,
      f"max={w.max():.3f}")
check("falloff does not rise with distance",
      bool(np.all(np.diff(w[np.argsort(d)]) <= 1e-12)))


# --------------------------------------------------------------------- patch

core, halo = brush.patch(POS, TOPO, CENTER, SET.radius, SET.rings)

check("the patch catches something", int(core.sum()) > 0, f"core={core.sum()}")
check("core and halo never overlap", not bool((core & halo).any()))
check("the halo wraps the core", int(halo.sum()) > 0, f"halo={halo.sum()}")
check("the patch is a small part of the mesh", core.sum() + halo.sum() < len(POS) * 0.1,
      f"{core.sum() + halo.sum()} of {len(POS)}")
check("more rings means a bigger core",
      int(brush.patch(POS, TOPO, CENTER, SET.radius, 4)[0].sum()) > int(core.sum()))


# ----------------------------------------------------------- drag, no solver

pulled = brush.drag(POS, CENTER, SET.radius, (0.0, -0.05, 0.0))
moved_by_drag = np.linalg.norm(pulled - POS, axis=1)

check("the drag moves the brushed area", float(moved_by_drag.max()) > 0.04,
      f"max={moved_by_drag.max() * 100:.1f} cm")
check("the drag touches nothing outside the radius",
      float(moved_by_drag[d > SET.radius].max(initial=0.0)) == 0.0)


# -------------------------------------------------------------------- stroke

out, stroke_core, moved = brush.stroke(
    POS, REST, TRIS, EDGES, TOPO, bvh, CENTER, (0.0, -0.05, 0.0), SET,
)

delta = np.linalg.norm(out - POS, axis=1)
outside = ~(stroke_core)

check("the stroke moves the core", moved > 0, f"{moved} vertices")
check("the stroke leaves the rest of the garment untouched",
      float(delta[outside].max(initial=0.0)) == 0.0,
      f"max={delta[outside].max(initial=0.0):.3e}")
check("the pulled cloth stays pulled",
      float(np.dot(out[np.argmax(delta)] - POS[np.argmax(delta)], [0, -1, 0])) > 0.0)


# --------------------------------------------------- a stroke into the body

#: Push straight at the centre of the body, so every brushed vertex ends up
#: inside it unless the solver pushes them back out.
inward = brush.stroke(
    POS, REST, TRIS, EDGES, TOPO, bvh, CENTER, (0.0, 0.10, 0.0), SET,
    iterations=6,
)[0]

standoff = project.measure_standoff(inward[core], bvh, 0.5)
check("a stroke into the body does not leave cloth inside it",
      float(standoff.min()) > -0.001, f"worst={standoff.min() * 1000:.2f} mm")


# ------------------------------------------------------------------ the cost

#: Twenty strokes in a row, which is what a second of dragging looks like.
t0 = time.perf_counter()
p = POS
for i in range(20):
    p = brush.stroke(
        p, REST, TRIS, EDGES, TOPO, bvh, CENTER, (0.0, -0.002, 0.0), SET,
    )[0]
per_stroke = (time.perf_counter() - t0) / 20

check("a stroke fits in a frame", per_stroke < 0.030,
      f"{per_stroke * 1000:.1f} ms on {len(POS)} vertices")


# -------------------------------------------------- cloth turned inside out

#: What the first user of the brush saw: patches of red in Blender's face
#: orientation overlay after a few strokes, which is cloth whose normal has
#: ended up pointing back at the body.
#:
#: The fixture is a sphere at the origin, so "away from the body" is the
#: direction of the face's own centroid. Measuring against the ORIGINAL
#: normal instead would be wrong: cloth dragged a third of the way round a
#: sphere has every right to have rotated past 90 degrees without being
#: inside out.
def face_normals(p):
    a, b, c = p[TRIS[:, 0]], p[TRIS[:, 1]], p[TRIS[:, 2]]
    return np.cross(b - a, c - a)


def inside_out(p):
    centres = p[TRIS].mean(axis=1)
    outward = centres / np.linalg.norm(centres, axis=1)[:, None]
    return int(((face_normals(p) * outward).sum(axis=1) < 0).sum())


def gesture(events, delta, settings=SET, start=None):
    pos = POS.copy()
    centre = (CENTER if start is None else np.asarray(start, dtype=np.float64)).copy()
    delta = np.asarray(delta, dtype=np.float64)
    for _ in range(events):
        pos, _, _ = brush.stroke(pos, REST, TRIS, EDGES, TOPO, bvh, centre, delta, settings)
        centre = centre + delta
    return pos


check("the garment starts with nothing inside out", inside_out(POS) == 0)
check("a long tangential stroke leaves nothing inside out",
      inside_out(gesture(40, (0.011, 0.0, 0.0))) == 0)
check("a long diagonal stroke leaves nothing inside out",
      inside_out(gesture(40, (0.011, 0.004, 0.0))) == 0,
      f"{inside_out(gesture(40, (0.011, 0.004, 0.0)))} faces")
check("a stroke pushed into the body leaves nothing inside out",
      inside_out(gesture(20, (0.0, 0.008, 0.0))) == 0)

#: One event that jumps further than the brush is wide: a cursor warped
#: across the screen, or a stroke that survived a zoom. Sub-stepping alone
#: does not save this one, because the fold arrives as a single step; the
#: guard in `stroke` is what does.
check("one jump larger than the brush leaves nothing inside out",
      inside_out(gesture(1, (0.11, 0.11, 0.0))) == 0,
      f"{inside_out(gesture(1, (0.11, 0.11, 0.0)))} faces")

#: The sub-step count is the part that can be reasoned about rather than
#: only measured: the smoothstep's steepest slope is 1.5 / radius, so a move
#: of radius / 1.5 flattens the triangles under it and anything past that
#: turns them over.
check("a move inside the safe limit is not split",
      brush.drag_steps((0.01, 0.0, 0.0), 0.06) == 1)
check("a move past the safe limit is split",
      brush.drag_steps((0.04, 0.0, 0.0), 0.06) > 1,
      f"{brush.drag_steps((0.04, 0.0, 0.0), 0.06)} pieces")
check("a pathological jump is still bounded",
      brush.drag_steps((10.0, 0.0, 0.0), 0.06) == 16)
check("a stroke that does not move is one piece",
      brush.drag_steps((0.0, 0.0, 0.0), 0.06) == 1)


# ----------------------------------------------------- the operator's wiring

#: The modal operator cannot run under --background: there is no viewport and
#: no mouse. What can be checked here is the part that does not need either,
#: and it is the part that breaks silently: a property renamed in props.py
#: while ops.py still asks for the old name.
drapy.register()
scene_settings = bpy.context.scene.drapy
try:
    wired = ops._brush_settings(scene_settings)
    check("the panel settings reach the brush", wired.radius == scene_settings.brush_radius,
          f"radius={wired.radius}")
    check("the brush inherits the fit's clearance", wired.offset == scene_settings.offset)
    check("the drag itself never tightens", wired.tighten == 0.0)
    check("the release tightening comes from the panel",
          wired.settle_tighten == scene_settings.brush_tighten)
    check("the mirror switch exists on the panel",
          hasattr(scene_settings, "brush_mirror"))
    check("the stroke relaxes more than once per event",
          wired.relax_iterations >= 3, f"{wired.relax_iterations}")
    check("the panel can tell the brush is running",
          scene_settings.brush_running is False)
except Exception as exc:  # noqa: BLE001
    check("the panel settings reach the brush", False, repr(exc))

check("the brush operator is registered", hasattr(bpy.ops.drapy, "brush"))

#: Trap 5, which cost the brush its cursor. `bpy.context.area` hands back a
#: fresh Python wrapper on every access, so `is` against a stored one is
#: always False and the draw callback returned before drawing anything. The
#: check uses RenderSettings because it is a non ID struct like Area and,
#: unlike Area, it exists under --background.
_a = bpy.context.scene.render
_b = bpy.context.scene.render
check("the fixture reproduces trap 5", _a is not _b)
check("the brush compares areas by pointer, not by identity",
      ops._same_area(_a, _b))
check("two different areas do not compare equal",
      not ops._same_area(_a, bpy.context.scene.cycles
                         if hasattr(bpy.context.scene, "cycles")
                         else bpy.context.scene.view_settings))
check("the brush does not offer itself outside a viewport",
      not bpy.ops.drapy.brush.poll())


# -------------------------------------------------------------------- mirror

#: Off the middle on purpose: a centre at x=0 is its own reflection and would
#: pass every test below without the mirror doing anything.
SIDE = np.array([0.30, -0.32, 0.0])
MIRROR = brush.mirror_matrix(np.eye(4))

c2, d2 = brush.mirror_stroke(MIRROR, SIDE, (0.04, 0.01, 0.0))
check("the mirror flips the centre across x",
      bool(np.allclose(c2, [-0.30, -0.32, 0.0], atol=1e-9)), f"c2={c2}")
check("the mirror flips the delta across x",
      bool(np.allclose(d2, [-0.04, 0.01, 0.0], atol=1e-9)), f"d2={d2}")

#: A garment that does not sit at the origin still has its own middle. The
#: reflection has to be through the object's local YZ plane, not the world's,
#: so a piece on a character standing at x=3 mirrors onto itself and not onto
#: empty space three metres away.
offset_matrix = np.eye(4)
offset_matrix[0, 3] = 3.0
off_c, off_d = brush.mirror_stroke(brush.mirror_matrix(offset_matrix),
                                   [3.30, -0.32, 0.0], (0.04, 0.0, 0.0))
check("the mirror plane belongs to the garment, not the world",
      bool(np.allclose(off_c, [2.70, -0.32, 0.0], atol=1e-9)), f"c={off_c}")
check("the mirrored delta ignores the translation",
      bool(np.allclose(off_d, [-0.04, 0.0, 0.0], atol=1e-9)), f"d={off_d}")

one_side, one_core, _ = brush.stroke(
    POS, REST, TRIS, EDGES, TOPO, bvh, SIDE, (0.0, -0.05, 0.0), SET,
)
both, both_core, _ = brush.stroke(
    POS, REST, TRIS, EDGES, TOPO, bvh, SIDE, (0.0, -0.05, 0.0), SET,
    mirror=MIRROR,
)

right = POS[:, 0] > 0.15
left = POS[:, 0] < -0.15
one_left = int((np.linalg.norm(one_side - POS, axis=1)[left] > 1e-6).sum())
both_right = int((np.linalg.norm(both - POS, axis=1)[right] > 1e-6).sum())
both_left = int((np.linalg.norm(both - POS, axis=1)[left] > 1e-6).sum())

check("without the mirror the other side stays put", one_left == 0, f"{one_left} moved")
check("with the mirror both sides move", both_right > 0 and both_left > 0,
      f"right={both_right} left={both_left}")
check("the mirror catches as much on each side",
      abs(both_right - both_left) <= max(1, int(0.2 * both_right)),
      f"right={both_right} left={both_left}")
check("the mirrored core is the one sided core plus its twin",
      int(both_core.sum()) > int(one_core.sum()),
      f"{both_core.sum()} against {one_core.sum()}")


# ----------------------------------------------------- settling onto the body

#: The complaint that this answers: the cloth stayed wherever the hand left
#: it. Pull a patch straight out into the air and let it settle both ways.
OUT = np.array([0.0, -0.08, 0.0])
lifted = brush.drag(POS, CENTER, SET.radius, OUT)
pull_core, pull_halo = brush.patch(POS, TOPO, CENTER, SET.radius, SET.rings)
lifted = np.where(pull_core[:, None], lifted, POS)

loose, _ = brush.settle(lifted, REST, TRIS, EDGES, TOPO, bvh,
                        pull_core, pull_halo, SET, iterations=8, tighten=0.0)
snug, _ = brush.settle(lifted, REST, TRIS, EDGES, TOPO, bvh,
                       pull_core, pull_halo, SET, iterations=8, tighten=1.0)

loose_r = float(np.linalg.norm(loose[pull_core], axis=1).mean())
snug_r = float(np.linalg.norm(snug[pull_core], axis=1).mean())
skin = 0.40 + SET.offset

check("with tighten 0 the cloth stays where it was dropped",
      loose_r > skin + 0.01, f"mean radius {loose_r:.4f} against skin {skin:.4f}")
check("with tighten 1 the cloth lies back on the body",
      snug_r < loose_r - 0.01, f"{snug_r:.4f} against {loose_r:.4f}")
check("tightening does not push the cloth through the skin",
      float(np.linalg.norm(snug[pull_core], axis=1).min()) > 0.40 - 1e-4,
      f"closest {np.linalg.norm(snug[pull_core], axis=1).min():.4f}")
check("tightening still leaves the rest of the garment alone",
      float(np.abs(snug[~(pull_core | pull_halo)] - POS[~(pull_core | pull_halo)]).max()) == 0.0)


# ------------------------------------------------- the brush follows the fit

#: The brush ran the springs whatever the panel said, so a piece fitted with
#: ARAP and then brushed had two different relaxations in it and the seam
#: between them showed. `relax_method` now comes from the same control the
#: fit reads. What is checked here is that it arrives, that it changes the
#: answer, that it keeps both of the brush's promises, and what it costs.
ARAP_SET = brush.BrushSettings(relax_method="arap")

check("the panel's relaxation method reaches the brush",
      ops._brush_settings(scene_settings).relax_method
      == scene_settings.relax_method,
      f"({scene_settings.relax_method})")
check("and so does the ARAP strength",
      ops._brush_settings(scene_settings).arap_strength
      == scene_settings.arap_strength)
check("the brush defaults to the springs, as the panel does",
      brush.BrushSettings().relax_method == "springs")

springs_settled, springs_moved = brush.settle(
    lifted, REST, TRIS, EDGES, TOPO, bvh, pull_core, pull_halo, SET,
    iterations=8, tighten=1.0)
arap_settled, arap_moved = brush.settle(
    lifted, REST, TRIS, EDGES, TOPO, bvh, pull_core, pull_halo, ARAP_SET,
    iterations=8, tighten=1.0)

check("ARAP settles the patch too", arap_moved > 0,
      f"({arap_moved} vertices against {springs_moved} with the springs)")
check("and it lands somewhere else than the springs do",
      float(np.abs(arap_settled - springs_settled).max()) > 1e-6,
      f"({np.abs(arap_settled - springs_settled).max() * 1000:.2f} mm apart "
      "at the furthest)")
check("ARAP still leaves the rest of the garment untouched, exactly",
      float(np.abs(arap_settled[~(pull_core | pull_halo)]
                   - POS[~(pull_core | pull_halo)]).max()) == 0.0)
check("ARAP does not push the cloth through the skin",
      float(np.linalg.norm(arap_settled[pull_core], axis=1).min())
      > 0.40 - 1e-4,
      f"(closest {np.linalg.norm(arap_settled[pull_core], axis=1).min():.4f})")
check("and nothing came out non finite", bool(np.isfinite(arap_settled).all()))

#: The same gesture that found the inside out cloth, run with ARAP. It holds
#: shear, which the springs do not, so if either method were going to turn a
#: face over on a long drag it would show here.
check("a long diagonal stroke under ARAP leaves nothing inside out",
      inside_out(gesture(40, (0.011, 0.004, 0.0), settings=ARAP_SET)) == 0,
      f"({inside_out(gesture(40, (0.011, 0.004, 0.0), settings=ARAP_SET))} "
      "faces)")

#: What it costs per event, which is the question that decides whether this
#: can be on while the mouse is moving. ARAP rebuilds the patch's cotangent
#: weights on every call, because the patch is a different sub mesh each
#: time, and that is the part the springs do not pay.
t0 = time.perf_counter()
for _ in range(20):
    brush.stroke(POS, REST, TRIS, EDGES, TOPO, bvh, CENTER,
                 (0.004, 0.0, 0.0), ARAP_SET)
arap_stroke = (time.perf_counter() - t0) / 20
print(f"  ARAP stroke: {arap_stroke * 1000:.1f} ms an event against "
      f"{per_stroke * 1000:.1f} ms with the springs")
check("an ARAP stroke still fits in a frame", arap_stroke < 0.030,
      f"({arap_stroke * 1000:.1f} ms on {len(POS)} vertices)")


# -------------------------------------------------------------------- result

print()
print("FAILS:", len(FAILS), FAILS if FAILS else "")
