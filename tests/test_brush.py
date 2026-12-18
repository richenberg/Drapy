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
except Exception as exc:  # noqa: BLE001
    check("the panel settings reach the brush", False, repr(exc))

check("the brush operator is registered", hasattr(bpy.ops.drapy, "brush"))
check("the brush does not offer itself outside a viewport",
      not bpy.ops.drapy.brush.poll())


# -------------------------------------------------------------------- result

print()
print("FAILS:", len(FAILS), FAILS if FAILS else "")
