"""Renders a before and after of a fit, with no viewport and nobody watching.

The README has a logo and no picture of the addon doing anything, and the
tutorial has no screenshots. A panel screenshot needs a person at a screen. A
picture of the cloth before and after does not: Blender renders in background
mode, and the fit itself has never needed the interface.

    blender --background --factory-startup --python tools/render_fit.py -- \\
        --blend "C:/Users/metal/Downloads/Base_Female.blend" \\
        --body Body --garment uni_wool.001

Writes `dist/stills/before-front.png` and so on, two views by default, and
prints one line per file. With no `--blend` it builds a synthetic torso and
tube instead, which is enough to check the script and not enough for a README.

**It never saves the .blend it opens**, and it is the only tool here that
opens the user's own file at all. Nothing is written outside `--out`.

Workbench renders by default, because it is the engine that always works in
background mode and it needs no lamps. `--engine eevee` or `--engine cycles`
if the picture is going somewhere that deserves one, bearing in mind Cycles on
a CPU is minutes rather than seconds.
"""

from __future__ import annotations

import argparse
import pathlib
import sys

import bpy
from mathutils import Vector

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []

ap = argparse.ArgumentParser(prog="render_fit.py", add_help=True)
ap.add_argument("--blend", default=None, help="file to open, read only")
ap.add_argument("--body", default="Body")
ap.add_argument("--garment", default=None, help="defaults to the first mesh "
                "that is not the body")
ap.add_argument("--out", default=str(ROOT / "dist" / "stills"))
ap.add_argument("--engine", default="workbench",
                choices=("workbench", "eevee", "cycles"))
ap.add_argument("--res", type=int, default=1100)
ap.add_argument("--views", default="front,quarter")
ap.add_argument("--tighten", type=float, default=None,
                help="0 keeps each vertex's clearance, 1 tightens all of it. "
                     "Left alone, the file's own setting is used; the "
                     "synthetic fixture uses 1, or nothing visible happens")
args = ap.parse_args(argv)

OUT = pathlib.Path(args.out)
OUT.mkdir(parents=True, exist_ok=True)

ENGINES = {
    "workbench": "BLENDER_WORKBENCH",
    "eevee": "BLENDER_EEVEE_NEXT",
    "cycles": "CYCLES",
}

VIEWS = {
    #            direction the camera looks FROM, in world space
    "front":   Vector((0.0, -1.0, 0.08)),
    "quarter": Vector((0.85, -0.85, 0.25)),
    "side":    Vector((1.0, 0.0, 0.08)),
    "back":    Vector((0.0, 1.0, 0.08)),
}


def load() -> tuple[bpy.types.Object, bpy.types.Object]:
    if args.blend:
        path = pathlib.Path(args.blend)
        if not path.exists():
            raise SystemExit(f"no such file: {path}")
        # load_ui off: the file's own window layout is irrelevant here and
        # loading it in background mode is a way to get a surprise.
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
        body = bpy.data.objects.get(args.body)
        if body is None:
            names = [o.name for o in bpy.data.objects if o.type == "MESH"]
            raise SystemExit(f"no object named {args.body!r}. Meshes: {names}")
        if args.garment:
            garment = bpy.data.objects.get(args.garment)
            if garment is None:
                raise SystemExit(f"no object named {args.garment!r}")
        else:
            garment = next((o for o in bpy.data.objects
                            if o.type == "MESH" and o is not body), None)
            if garment is None:
                raise SystemExit("found no second mesh to use as the garment")
        return body, garment

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24)
    body = bpy.context.active_object
    body.name = "Body"
    body.scale = (0.30, 0.20, 0.55)
    bpy.ops.object.transform_apply(scale=True)
    # end_fill_type NOTHING, rather than deleting the caps afterwards: in edit
    # mode everything is selected, so `mesh.delete(type="ONLY_FACE")` takes
    # every face in the tube and leaves a garment with no surface to fit.
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.42, depth=0.7,
                                        end_fill_type="NOTHING")
    garment = bpy.context.active_object
    garment.name = "Garment"
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.subdivide(number_cuts=24)
    bpy.ops.object.mode_set(mode="OBJECT")
    return body, garment


def frame(garment: bpy.types.Object, body: bpy.types.Object):
    """One camera, reused for every view, framed on the garment."""
    pts = [garment.matrix_world @ Vector(c) for c in garment.bound_box]
    lo = Vector((min(p[i] for p in pts) for i in range(3)))
    hi = Vector((max(p[i] for p in pts) for i in range(3)))
    center = (lo + hi) * 0.5
    span = max((hi - lo).length, 1e-3)

    cam_data = bpy.data.cameras.new("DrapyStillCam")
    cam = bpy.data.objects.new("DrapyStillCam", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    return cam, center, span


def shade(body: bpy.types.Object, garment: bpy.types.Object):
    scene = bpy.context.scene
    scene.render.engine = ENGINES[args.engine]
    scene.render.resolution_x = scene.render.resolution_y = args.res
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"

    if args.engine == "workbench":
        sh = scene.display.shading
        sh.light = "STUDIO"
        sh.color_type = "OBJECT"
        sh.show_shadows = True
        sh.show_cavity = True
        scene.display.render_aa = "16"
        # Colour by object, so the cloth reads against the skin in a still
        # that has no materials and no lamps.
        body.color = (0.62, 0.55, 0.50, 1.0)
        garment.color = (0.20, 0.42, 0.75, 1.0)
    elif args.engine == "cycles":
        scene.cycles.samples = 64

    if args.engine != "workbench" and not any(
            o.type == "LIGHT" for o in bpy.data.objects):
        for key, loc, energy in (("key", (2.0, -2.0, 2.4), 900.0),
                                 ("fill", (-2.2, -1.2, 1.2), 300.0)):
            data = bpy.data.lights.new(f"Drapy_{key}", type="AREA")
            data.energy = energy
            data.size = 2.0
            lamp = bpy.data.objects.new(f"Drapy_{key}", data)
            lamp.location = loc
            lamp.rotation_euler = (Vector((0.0, 0.0, 1.2)) - Vector(loc)) \
                .to_track_quat("-Z", "Y").to_euler()
            scene.collection.objects.link(lamp)


def shoot(cam, center: Vector, span: float, tag: str) -> list[str]:
    written = []
    for name in [v.strip() for v in args.views.split(",") if v.strip()]:
        direction = VIEWS.get(name)
        if direction is None:
            print(f"  unknown view {name!r}, known: {', '.join(VIEWS)}")
            continue
        cam.location = center + direction.normalized() * (span * 1.9)
        cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y") \
            .to_euler()
        path = OUT / f"{tag}-{name}.png"
        bpy.context.scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        print(f"  wrote {path}")
        written.append(str(path))
    return written


body, garment = load()
print(f"body {body.name} ({len(body.data.vertices)} verts), "
      f"garment {garment.name} ({len(garment.data.vertices)} verts)")

shade(body, garment)
cam, center, span = frame(garment, body)
shoot(cam, center, span, "before")

import drapy  # noqa: E402  (after sys.path, and after the file is open)

drapy.register()
scene = bpy.context.scene
scene.drapy.body = body
scene.drapy.garment = garment

tighten = args.tighten
if tighten is None and not args.blend:
    # The synthetic tube starts 120 mm off a 300 mm body and the addon's
    # default preserves that clearance, so the fit correctly does almost
    # nothing and the still shows a tube next to a sphere. A real garment is
    # already near the body and does not need this.
    tighten = 1.0
if tighten is not None:
    scene.drapy.tighten = tighten
print(f"tighten: {scene.drapy.tighten}")

# The fit needs the garment active and selected, the way a click leaves it.
bpy.ops.object.select_all(action="DESELECT")
garment.select_set(True)
bpy.context.view_layer.objects.active = garment

result = bpy.ops.drapy.fit()
print(f"drapy.fit: {result}")

shoot(cam, center, span, "after")

# Said out loud because the one thing this script must never do is save.
print("done, and the .blend was not written to")
