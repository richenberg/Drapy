"""Runs every panel's `draw()` in every combination, against a stand in layout.

A broken panel shows up in none of the other tests: the addon registers, the
operators run, the suite goes green, and then the user opens the sidebar and
sees an `AttributeError` where the panel should be. This test closes that
hole.

A `UILayout` cannot be built from Python, and passing the class as `self`
breaks at `self.layout`; those were the two earlier attempts. The stand in
accepts the layout calls and checks the two things that actually break in
the user's face: **a property name that does not exist** and **an operator id
that does not exist**. On top of that, any error inside `draw` is a failure.

Runs with the addon INSTALLED (no `--factory-startup`), because that is how
the user has it.
"""
import sys
import bpy, addon_utils

addon_utils.enable("drapy", default_set=False, persistent=False)

for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.mesh.primitive_cube_add(); body = bpy.context.active_object
bpy.ops.mesh.primitive_uv_sphere_add(); garment = bpy.context.active_object
e = bpy.data.objects.new("M", None); bpy.context.scene.collection.objects.link(e)
bpy.context.view_layer.update()

PROBLEMS = []


class FakeOp:
    def __init__(self, idname):
        self.idname = idname
    def __setattr__(self, k, v):
        object.__setattr__(self, k, v)


class FakeLayout:
    active = True
    alert = False
    enabled = True
    scale_y = 1.0
    use_property_split = False
    use_property_decorate = False

    def _sub(self, *a, **k):
        return FakeLayout()
    box = row = column = split = grid_flow = column_flow = _sub

    def label(self, *a, **k):
        pass

    def separator(self, *a, **k):
        pass

    def prop(self, data, name, **k):
        try:
            rna = data.bl_rna.properties
        except AttributeError:
            PROBLEMS.append(f"prop on an object with no bl_rna: {name}")
            return
        if name not in rna.keys():
            PROBLEMS.append(f"property does not exist: {name}")

    def operator(self, idname, **k):
        mod, _, fn = idname.partition(".")
        if not hasattr(getattr(bpy.ops, mod, None), fn):
            PROBLEMS.append(f"operator does not exist: {idname}")
        return FakeOp(idname)

    def operator_menu_enum(self, *a, **k):
        return FakeOp("?")

    def template_ID(self, *a, **k):
        pass


class FakePanel:
    def __init__(self):
        self.layout = FakeLayout()


s = bpy.context.scene.drapy
s.body, s.garment = body, garment

from drapy import ui as _ui
n = 0
for name in sorted(dir(_ui)):
    cls = getattr(_ui, name)
    if not (isinstance(cls, type) and name.startswith("DR_PT_")):
        continue
    for mirror in (True, False):
        for marker in (e, None):
            for body_marker in (e, None):
                for bust in (True, False):
                    s.bust_mirror = mirror
                    s.bust_marker = marker
                    s.bust_body_marker = body_marker
                    s.use_bust = bust
                    n += 1
                    for method in ("draw", "draw_header"):
                        fn = cls.__dict__.get(method)
                        if fn is None:
                            continue
                        try:
                            fn(FakePanel(), bpy.context)
                        except Exception as exc:   # noqa: BLE001
                            PROBLEMS.append(
                                f"{name}.{method} mirror={mirror} "
                                f"m={marker is not None} bm={body_marker is not None} "
                                f"bust={bust}: {type(exc).__name__}: {exc}"
                            )

seen = []
for p in PROBLEMS:
    if p not in seen:
        seen.append(p)
print(f"CHK {n} panel combinations:", "ok" if not seen else f"{len(seen)} problem(s)")
for p in seen[:12]:
    print("CHK FAIL", p)
sys.exit(1 if seen else 0)
