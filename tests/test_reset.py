"""Reset the garment: the way back out of a fit you did not want.

Drapy changes the user's mesh in place. Until now the only way back was
Ctrl+Z, which is gone the moment the file is saved and reopened, and which a
user who fitted, brushed, fitted again and then looked at the result has no
practical way to walk back. So the first time Drapy touches a piece it keeps
the shape it arrived in, as a mesh attribute, and a button puts it back.

An attribute and not a scene level stash: it survives save and load, it is
copied with the object, and it cannot drift away from the mesh it belongs to.
"""

import sys

import bmesh
import bpy
import numpy as np

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402,F401
from drapy import ops  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def coords(mesh):
    flat = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", flat)
    return flat.reshape(-1, 3).astype(np.float64)


bpy.ops.wm.read_factory_settings(use_empty=True)
drapy.register()

bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=0.40)
body = bpy.context.active_object
body.name = "Body"

bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=0.44)
garment = bpy.context.active_object
garment.name = "Garment"

s = bpy.context.scene.drapy
s.body = body
s.garment = garment

mesh = garment.data
shape_as_it_arrived = coords(mesh)


# ------------------------------------------------------------- the snapshot

check("a fresh garment has nothing stored", not ops.has_original(garment))
check("the reset button is not offered with nothing to restore",
      not bpy.ops.drapy.reset_garment.poll())

check("the first touch stores the shape", ops.remember_original(mesh) is True)
check("the garment now has a stored shape", ops.has_original(garment))

#: The snapshot is the shape the piece ARRIVED in, so a second fit must not
#: overwrite it with the shape the first fit produced. That is the whole
#: point: reset goes back to the start, not back one step.
mesh.vertices[0].co.x += 0.10
check("the snapshot is not taken twice", ops.remember_original(mesh) is False)
check("the stored shape is still the original one",
      bool(np.allclose(ops.read_original(mesh).reshape(-1, 3)[0],
                       shape_as_it_arrived[0], atol=1e-6)))


# ------------------------------------------------------------- the way back

bpy.ops.drapy.reset_garment()
check("reset puts every vertex back",
      bool(np.allclose(coords(mesh), shape_as_it_arrived, atol=1e-6)),
      f"worst {np.abs(coords(mesh) - shape_as_it_arrived).max():.2e}")

#: Resetting twice is not an error and not a no-op worth reporting as one.
check("reset is offered again afterwards", bpy.ops.drapy.reset_garment.poll())
check("resetting an unchanged piece is still fine",
      bpy.ops.drapy.reset_garment() == {"FINISHED"})


# ------------------------------------------------------- a mesh that changed

#: If the user edited the mesh after the snapshot there is no honest mapping
#: from the old positions to the new vertices, and restoring by index would
#: scramble the piece. It has to refuse.
bm = bmesh.new()
bm.from_mesh(mesh)
bm.verts.ensure_lookup_table()
bm.verts.remove(bm.verts[0])
bm.to_mesh(mesh)
bm.free()
mesh.update()

check("a mesh edited after the snapshot cannot be restored",
      ops.read_original(mesh) is None,
      f"{len(mesh.vertices)} vertices now")
check("the attribute is still there to explain why",
      mesh.attributes.get(ops.ORIGINAL_ATTR) is not None)
#: A cancelled operator that reported an ERROR raises when it is called from
#: Python, which is the behaviour wanted: it is loud, and the user sees the
#: message. The test catches it and checks the mesh was left alone.
before = coords(mesh)
try:
    outcome = bpy.ops.drapy.reset_garment()
except RuntimeError as exc:
    outcome = {"CANCELLED"}
    refusal = str(exc)
else:
    refusal = ""
check("refusing to restore changes nothing",
      outcome == {"CANCELLED"} and bool(np.allclose(coords(mesh), before, atol=1e-9)))
check("the refusal says why", "vertex count" in refusal, refusal[:60])


# --------------------------------------------------------------- the fit too

#: The brush is not the only door in: a fit has to take the snapshot as well,
#: because most people will fit before they ever open the brush.
bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=0.44)
fresh = bpy.context.active_object
fresh.name = "Garment2"
s.garment = fresh
check("a fit stores the shape before changing it",
      bpy.ops.drapy.fit() == {"FINISHED"} and ops.has_original(fresh))


print()
print("FAILS:", len(FAILS), FAILS if FAILS else "")
