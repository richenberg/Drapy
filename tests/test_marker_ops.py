"""The marker by the user's path: an Empty in the scene and the panel buttons.

`test_marker.py` measures the maths; this one measures the wiring into
Blender: that the Empty is read in world space, that the mirror comes out on
the body's axis, that *Check* warns when the marker is left in the air, and
that *Fit* really does bring the cup down in the saved mesh.
"""

import os
import sys
import tempfile

import bpy
import numpy as np

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402

FAILS = []
NOTES = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


class Catch:
    """Captures what the operators reported.

    Half of what these operators do is the message they hand back: it is how
    the user learns how big the pull was, or that the marker is in the air.
    So the test reads the messages, and not only the `{'FINISHED'}`.

    The capture has to be at the **file descriptor**. `Operator.report` is C,
    and the text comes out of the process's stdout, below Python's
    `sys.stdout`, so neither `contextlib.redirect_stdout` nor replacing the
    method does anything. Replacing the method on the addon's subclass does
    not take either: the call resolves through RNA, not through the MRO.
    Both of those were tried before this.
    """

    def __enter__(self):
        NOTES.clear()
        self.tmp = tempfile.TemporaryFile(
            mode="w+", encoding="utf-8", errors="replace"
        )
        sys.stdout.flush()
        self.saved = os.dup(1)
        os.dup2(self.tmp.fileno(), 1)
        return self

    def __exit__(self, *a):
        sys.stdout.flush()
        os.dup2(self.saved, 1)
        os.close(self.saved)
        self.tmp.seek(0)
        for line in self.tmp.read().splitlines():
            for prefix, kind in (
                ("Info: ", "INFO"),
                ("Warning: ", "WARNING"),
                ("Error: ", "ERROR"),
            ):
                if line.startswith(prefix):
                    NOTES.append((kind, line[len(prefix):]))
                    break
        self.tmp.close()

    def last(self, kind=None):
        for k, t in reversed(NOTES):
            if kind is None or k == kind:
                return t
        return ""

    def all(self):
        return " | ".join(t for _, t in NOTES)

    def kinds(self):
        return {k for k, _ in NOTES}


# ------------------------------------------------------------------ fixture

BUST_Z = 0.18
CUP_Z = BUST_Z + 0.12
BULGE = 0.13
SIGMA = 0.105
CENTERS = {"l": (0.13, -0.270), "r": (-0.13, -0.270)}

_REGISTERED = []


def bulge(obj, z, groups=None):
    """Pushes the wall out in a gaussian, at both positions."""
    for v in obj.data.vertices:
        radial = np.array([v.co.x, v.co.y, 0.0])
        r = float(np.linalg.norm(radial))
        if r < 1e-6:
            continue
        radial /= r
        best, amount = None, 0.0
        for side, (cx, cy) in CENTERS.items():
            d2 = (v.co.x - cx) ** 2 + (v.co.y - cy) ** 2 + (v.co.z - z) ** 2
            a = BULGE * float(np.exp(-d2 / (2.0 * SIGMA**2)))
            if a > amount:
                best, amount = side, a
        v.co.x += radial[0] * amount
        v.co.y += radial[1] * amount
        if groups is not None and best is not None:
            (groups[best] if amount > 0.02 else groups["spine"]).add(
                [v.index], 1.0, "REPLACE"
            )
    obj.data.update()


def build(with_breast_bones=True):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    # `read_factory_settings` wipes the scene but does NOT unregister the
    # addon: the property group stays registered, and registering again
    # raises "already registered as a subclass".
    if not _REGISTERED:
        drapy.register()
        _REGISTERED.append(True)

    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=0.30, depth=1.2)
    body = bpy.context.active_object
    body.name = "Body"
    mod = body.modifiers.new(name="S", type="SUBSURF")
    mod.subdivision_type, mod.levels = "SIMPLE", 3
    bpy.ops.object.modifier_apply(modifier=mod.name)

    g = {"spine": body.vertex_groups.new(name="spine_02.x")}
    for side in CENTERS:
        g[side] = body.vertex_groups.new(
            name=(f"breast.{side}" if with_breast_bones else f"torso_{side}")
        )
    bulge(body, BUST_Z, g)

    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=0.325, depth=1.0)
    garment = bpy.context.active_object
    garment.name = "Top"
    mod = garment.modifiers.new(name="S", type="SUBSURF")
    mod.subdivision_type, mod.levels = "SIMPLE", 3
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bulge(garment, CUP_Z)

    return body, garment


def cup_apex(obj, z, side=+1.0):
    """`(index, world position)` of the cup's tip, on one side.

    The height is taken from the **nearest ring**, not from the height
    asked for: with simple `SUBSURF` the rings land at fixed heights and the
    design height is almost never one of them. Looking at the exact height
    finds nothing, which is how this was written first and it broke at once.
    """
    cands = [v for v in obj.data.vertices if v.co.y < -0.05 and v.co.x * side > 0.0]
    if not cands:
        raise RuntimeError("the fixture has no vertices at the front")
    target = min(cands, key=lambda v: abs(v.co.z - z)).co.z
    ring = [v for v in cands if abs(v.co.z - target) < 1e-4]
    bi = max(ring, key=lambda v: v.co.x**2 + v.co.y**2).index
    return bi, obj.matrix_world @ obj.data.vertices[bi].co


def add_empty(name, loc):
    e = bpy.data.objects.new(name, None)
    e.empty_display_type = "SPHERE"
    e.location = loc
    bpy.context.scene.collection.objects.link(e)
    bpy.context.view_layer.update()
    return e


def run(op):
    """Calls an operator and returns the set it hands back.

    An operator that reports `{'ERROR'}` makes `bpy.ops` raise
    `RuntimeError` instead of returning `{'CANCELLED'}`. Testing a refusal
    without this breaks the script at the first expected refusal.
    """
    try:
        return op()
    except RuntimeError:
        return {"CANCELLED"}


def world_z(obj, index):
    return (obj.matrix_world @ obj.data.vertices[index].co).z


def setup(body, garment, marker=None, body_marker=None):
    s = bpy.context.scene.drapy
    s.body, s.garment = body, garment
    s.use_bust = True
    s.bust_marker = marker
    s.bust_body_marker = body_marker
    s.bust_mirror = True
    s.bust_radius = 0.08
    s.use_evaluated_body = False
    return s


def main():
    # --------------------------------------------------------- the happy path
    body, garment = build(with_breast_bones=True)
    cup_i, cup_world = cup_apex(garment, CUP_Z)
    mirror_i, _ = cup_apex(garment, CUP_Z, side=-1.0)
    setup(body, garment, add_empty("Bust.L", cup_world))

    with Catch() as c:
        r = run(bpy.ops.drapy.bust_report)
    check("Check ran", r == {"FINISHED"}, f"({c.last()[:60]})")
    check("Check counts both sides", "2 marker" in c.last(),
          f"({c.last()[:70]})")
    check("Check does not complain about a marker in the air",
          "WARNING: the marker" not in c.all())

    before = world_z(garment, cup_i)
    with Catch() as c:
        r = run(bpy.ops.drapy.fit)
    check("Fit ran", r == {"FINISHED"})
    check("the summary says how big the pull was", "pulled" in c.last("INFO"),
          f"({c.last('INFO')[:80]})")

    after = world_z(garment, cup_i)
    check(
        "the cup came down in the saved mesh",
        before - after > 0.08,
        f"(z {before:.3f} -> {after:.3f}, came down "
        f"{(before - after) * 100:.1f} cm)",
    )
    check(
        "and it stopped near the chest's height",
        abs(after - BUST_Z) < 0.06,
        f"(z {after:.3f}, chest at {BUST_Z:.2f})",
    )

    # Compares the MIRRORED tip vertex, not the mean of a band: a band takes
    # in several heights and the mean says nothing, and it reported failures
    # for no reason.
    other_z = world_z(garment, mirror_i)
    check(
        "the mirror pulled the other side too",
        abs(other_z - after) < 0.02,
        f"(mirrored tip at z {other_z:.3f} against {after:.3f})",
    )

    with Catch() as c:
        r = run(bpy.ops.drapy.transfer_weights)
    check("Transfer weights ran", r == {"FINISHED"})
    names = {g.name for g in garment.vertex_groups}
    check("the garment got the breast groups",
          {"breast.l", "breast.r"} <= names, f"({sorted(names)})")

    # ----------------------------------------- a marker left in the air
    body, garment = build(with_breast_bones=True)
    _, cup_world = cup_apex(garment, CUP_Z)
    setup(
        body, garment,
        add_empty("Bust.Loose", (cup_world.x, cup_world.y - 0.10, cup_world.z)),
    )

    with Catch() as c:
        run(bpy.ops.drapy.bust_report)
    check(
        "Check warns when the marker is in the air",
        "WARNING: the marker" in c.all() and "WARNING" in c.kinds(),
        f"({c.last()[-60:]})",
    )

    # ----------------------------------------- a rig with no breast bone
    body, garment = build(with_breast_bones=False)
    cup_i, cup_world = cup_apex(garment, CUP_Z)
    setup(body, garment, add_empty("Bust.L2", cup_world))

    with Catch() as c:
        r = run(bpy.ops.drapy.bust_report)
    check(
        "with no breast bone, Check refuses and explains why",
        r == {"CANCELLED"} and "Marker on the body" in c.all(),
        f"({c.last()[:70]})",
    )

    before = world_z(garment, cup_i)
    with Catch() as c:
        r = run(bpy.ops.drapy.fit)
    check(
        "Fit still runs, with a warning, and pulls nothing",
        r == {"FINISHED"}
        and "WARNING" in c.kinds()
        and abs(before - world_z(garment, cup_i)) < 0.02,
        f"({c.last('WARNING')[:60]})",
    )

    # ------------------------- the same rig, with a marker on the body
    body, garment = build(with_breast_bones=False)
    cup_i, cup_world = cup_apex(garment, CUP_Z)
    _, target_world = cup_apex(body, BUST_Z)
    setup(
        body, garment,
        add_empty("Bust.L3", cup_world),
        add_empty("Chest.L", target_world),
    )

    with Catch() as c:
        r = run(bpy.ops.drapy.bust_report)
    check(
        "with a marker on the body, Check accepts",
        r == {"FINISHED"} and "marker on the body" in c.all(),
        f"({c.last()[:80]})",
    )

    before = world_z(garment, cup_i)
    with Catch() as c:
        r = run(bpy.ops.drapy.fit)
    after = world_z(garment, cup_i)
    check(
        "and the cup comes down just the same, with no bone at all",
        r == {"FINISHED"} and before - after > 0.08,
        f"(z {before:.3f} -> {after:.3f})",
    )

    # ---------------------------------------------------- with no marker
    body, garment = build(with_breast_bones=True)
    cup_i, _ = cup_apex(garment, CUP_Z)
    setup(body, garment, None)

    before = world_z(garment, cup_i)
    with Catch() as c:
        r = run(bpy.ops.drapy.fit)
    after = world_z(garment, cup_i)
    check(
        "with no marker the fit runs and pulls nothing",
        r == {"FINISHED"}
        and abs(before - after) < 0.02
        and "pulled" not in c.last("INFO"),
        f"(z {before:.3f} -> {after:.3f})",
    )

    print()
    if FAILS:
        print("FAILS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_marker_ops.py: all good")


main()
