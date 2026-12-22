"""Operators: the bridge between Blender and the numeric core."""

from __future__ import annotations

import math
import time
from contextlib import contextmanager

import blf
import bpy
import gpu
import numpy as np
from bpy.types import Operator
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector

from .core import brush, markers, meshdata, pipeline, posewarp, weights as wmod
from .props import (
    BUST_GROUP,
    BUST_WORDS,
    LEGACY_GROUPS,
    RIGIDITY_GROUP,
    SHRINK_GROUP,
)


# ---------------------------------------------------------------- utilities


def find_armature(obj):
    """The skeleton that deforms this object, by modifier or by parenting."""
    if obj is None:
        return None
    for m in obj.modifiers:
        if m.type == "ARMATURE" and m.object is not None:
            return m.object
    if obj.parent is not None and obj.parent.type == "ARMATURE":
        return obj.parent
    return None


def bone_selected(pose_bone) -> bool:
    """Is this bone selected, on every Blender the manifest claims?

    Blender 5 put the selection on `PoseBone.select`. A comment here used to
    say that `PoseBone.select` exists in 4.x as well, and it does not: on 4.5
    it raises `AttributeError`, which took out *Pose arms* and the panel that
    draws above it, since a draw that raises shows an error where the sidebar
    should be. Nothing caught it, because the suite only ever ran on 5.1 and
    because `run_tests.sh` counted a crashed test as a pass until trap 22.

    `Bone.select` is the one that has always been there, so it is the
    fallback and not the first choice: on 5 the two can disagree and the pose
    bone is the one the user clicked.
    """
    select = getattr(pose_bone, "select", None)
    if select is not None:
        return bool(select)
    bone = getattr(pose_bone, "bone", None)
    return bool(bone is not None and bone.select)


def is_posed(armature) -> bool:
    """Is the skeleton in a pose other than the rest pose?"""
    if armature is None or armature.data.pose_position == "REST":
        return False
    identity = Matrix.Identity(4)
    return any(bone.matrix_basis != identity for bone in armature.pose.bones)


@contextmanager
def rest_pose(context, armature, enabled: bool):
    """Puts the skeleton at rest during the work and gives the pose back after.

    A garment modelled in T-pose does not touch a body in A-pose: the sleeve
    sits tens of centimetres from the arm, and the nearest point becomes the
    **torso**. Fitting and transferring weights in the rest pose settles that
    at the root; the Armature modifier itself then takes the garment to the
    current pose.
    """
    if armature is None or not enabled or armature.data.pose_position == "REST":
        yield False
        return

    previous = armature.data.pose_position
    armature.data.pose_position = "REST"
    context.view_layer.update()
    try:
        yield True
    finally:
        armature.data.pose_position = previous
        context.view_layer.update()


def bone_matrices(armature):
    """`(names, pose, rest)`, the bone matrices in the skeleton's space."""
    names = [pb.name for pb in armature.pose.bones]
    pose = np.stack([meshdata.matrix_to_np(pb.matrix) for pb in armature.pose.bones])
    rest = np.stack(
        [meshdata.matrix_to_np(armature.data.bones[n].matrix_local) for n in names]
    )
    return names, pose, rest


def garment_weight_matrix(garment, mesh, names) -> np.ndarray:
    """The garment's weights as an (N, n_bones) matrix, in `names` order."""
    col = {}
    for vg in garment.vertex_groups:
        if vg.name in names:
            col[vg.index] = names.index(vg.name)

    w = np.zeros((len(mesh.vertices), len(names)), dtype=np.float64)
    if not col:
        return w
    for vi, v in enumerate(mesh.vertices):
        for g in v.groups:
            j = col.get(g.group)
            if j is not None:
                w[vi, j] = g.weight
    return w


def pose_snapshot(armature) -> str:
    """Serialises the current pose, to give it back exactly as it was."""
    import json

    return json.dumps(
        {pb.name: [c for row in pb.matrix_basis for c in row]
         for pb in armature.pose.bones}
    )


def pose_restore(armature, blob: str) -> int:
    """Restores the pose from `pose_snapshot`. Returns how many bones moved."""
    import json

    try:
        data = json.loads(blob)
    except (ValueError, TypeError):
        return 0

    n = 0
    for name, flat in data.items():
        pb = armature.pose.bones.get(name)
        if pb is None:
            continue
        m = Matrix([flat[0:4], flat[4:8], flat[8:12], flat[12:16]])
        if pb.matrix_basis != m:
            pb.matrix_basis = m
            n += 1
    return n


def lateral_axis(body) -> int:
    """Which horizontal axis carries the body's width: 0 (X) or 1 (Y)."""
    pts = np.array([list(body.matrix_world @ Vector(c)) for c in body.bound_box])
    size = pts.max(axis=0) - pts.min(axis=0)
    return 0 if size[0] >= size[1] else 1


# Name hints. They are a tiebreak, not a rule: a rig can come in any
# language, or with no name at all that helps.
_ARM_WORDS = ("arm", "braco", "braço", "shoulder", "ombro", "humerus",
              "upperarm", "clavicle", "clavicula", "clavícula")
_NOT_ARM_WORDS = ("leg", "perna", "thigh", "coxa", "femur", "fêmur", "shin",
                  "canela", "calf", "panturrilha", "foot", "pe", "pé", "toe",
                  "dedo", "finger", "thumb", "polegar", "knee", "joelho",
                  "ankle", "tornozelo", "hip", "quadril", "pelvis", "pelve")


def is_control_rig(armature) -> bool:
    """A control rig (Auto-Rig Pro, Rigify): most of its bones do not deform.

    In a rig like that there is no right bone to pose automatically: the ones
    that deform are driven by constraints coming from the controllers, and
    rotating them directly does nothing. The controller is what poses it, by
    hand.
    """
    bones = armature.data.bones
    if len(bones) < 40:
        return False
    deform = sum(1 for b in bones if b.use_deform)
    return deform < 0.6 * len(bones)


def _poseable(pb, body_groups) -> bool:
    """Does rotating this bone really move the mesh?

    It has to deform the body and **not** have a constraint: a bone with a
    constraint is driven by another one, and whatever is written into its pose
    is overwritten.
    """
    return (
        pb.bone.use_deform
        and pb.name in body_groups
        and len(pb.constraints) == 0
    )


def detect_arm_bones(armature, body):
    """Finds the arm bones: the longest on each side, pointing sideways.

    Two real traps, both of them seen in a user's rig:

    * The **thigh** was winning the tiebreak. On a stylised character the hip
      sits at 65% of the height, above the shoulder cut, the legs spread far
      enough to look lateral, and the thigh is longer than the arm. Hence leg
      names being discarded up front.
    * In a control rig what was left over were **IK** bones (`forearm_ik`),
      which deform nothing. Hence only bones that deform the body and have no
      constraint getting in.

    Returns `([], axis)` when there is no legitimate candidate: refusing is
    better than rotating some arbitrary bone.
    """
    ax = lateral_axis(body)

    # In a control rig there is no right answer and the candidates left over
    # are misleading: in the rig that was tested, after discarding IK and
    # bones with a constraint, `c_arm_twist_offset` was still there, and that
    # one twists the arm instead of lifting it. Better to refuse and send the
    # user to the controllers.
    if is_control_rig(armature):
        return [], ax

    pts = np.array([list(body.matrix_world @ Vector(c)) for c in body.bound_box])
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    height = max(hi[2] - lo[2], 1e-6)
    shoulder_z = lo[2] + 0.62 * height
    centre = (lo[ax] + hi[ax]) * 0.5
    half = max((hi[ax] - lo[ax]) * 0.5, 1e-6)
    depth = 1 - ax
    body_groups = {g.name for g in body.vertex_groups}

    best = {}
    for pb in armature.pose.bones:
        if not _poseable(pb, body_groups):
            continue

        low = pb.name.lower()
        if any(w in low for w in _NOT_ARM_WORDS) and not any(
            w in low for w in _ARM_WORDS
        ):
            continue

        head = armature.matrix_world @ pb.bone.head_local
        tail = armature.matrix_world @ pb.bone.tail_local
        d = tail - head
        if d.length < 1e-6:
            continue
        length = d.length
        d = d / length

        if head.z < shoulder_z:                  # arm starts at shoulder height
            continue
        if abs(d[ax]) < 0.35 or abs(d[ax]) <= abs(d[depth]):
            continue                             # does not point sideways
        side_off = (head[ax] - centre) / half
        if abs(side_off) < 0.05:                 # on the middle line: the spine
            continue

        # An arm moves away from the body: the tip ends up further out
        # than the root.
        if abs(tail[ax] - centre) <= abs(head[ax] - centre):
            continue

        side = 1 if side_off > 0 else -1
        score = length + (0.5 * height if any(w in low for w in _ARM_WORDS) else 0.0)
        if side not in best or score > best[side][1]:
            best[side] = (pb, score)

    return [pb for pb, _ in best.values()], ax


def _ancestor_posed(pb) -> bool:
    identity = Matrix.Identity(4)
    p = pb.parent
    while p is not None:
        if p.matrix_basis != identity:
            return True
        p = p.parent
    return False


def _eval_mesh(obj, context, use_evaluated: bool):
    """Returns `(mesh, matrix_world, owner)`.

    `owner` has to be released with `to_mesh_clear()` when it comes from an
    evaluation with modifiers.
    """
    if use_evaluated:
        depsgraph = context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(depsgraph)
        return eval_obj.to_mesh(), obj.matrix_world.copy(), eval_obj
    return obj.data, obj.matrix_world.copy(), None


def _find_group(obj, name: str):
    """The group asked for, or the old group with the same role, or None."""
    vg = obj.vertex_groups.get(name)
    if vg is not None:
        return vg
    legacy = LEGACY_GROUPS.get(name)
    return obj.vertex_groups.get(legacy) if legacy else None


def _group_weights(obj, mesh, name: str) -> np.ndarray | None:
    """A vertex group's weights as an (N,) array, or None if there is none."""
    vg = _find_group(obj, name)
    if vg is None:
        return None

    n = len(mesh.vertices)
    out = np.zeros(n, dtype=np.float64)
    idx = vg.index
    for vi, v in enumerate(mesh.vertices):
        for g in v.groups:
            if g.group == idx:
                out[vi] = g.weight
                break
    return out


def body_bust_groups(body) -> list[str]:
    """The body's vertex groups that mark the bust.

    The normal route is the rig's **breast bones**, which nearly every
    character already comes with.

    A `Drapy_Bust` painted on the body still takes priority, but the addon no
    longer asks anyone to paint that and the panel does not offer the brush:
    marking the bust became the marker's job. The reading stays here only so
    that whoever painted before is not broken, by the same rule as the groups
    with the `MT_` prefix: **read, never written again.** Anyone with no
    breast bone and no painting points at the tip with an Empty, under
    *Marker on the body*.
    """
    painted = _find_group(body, BUST_GROUP)
    if painted is not None:
        return [painted.name]
    names = [g.name for g in body.vertex_groups]
    return [n for n in names if any(w in n.lower() for w in BUST_WORDS)]


def body_bust_mask(body, mesh, threshold: float = 0.05) -> np.ndarray:
    """Boolean mask (n_body_vertices,) of the bust region."""
    n = len(mesh.vertices)
    names = body_bust_groups(body)
    if not names:
        return np.zeros(n, dtype=bool)

    want = {body.vertex_groups[x].index for x in names}
    out = np.zeros(n, dtype=np.float64)
    for vi, v in enumerate(mesh.vertices):
        out[vi] = sum(g.weight for g in v.groups if g.group in want)
    return out > threshold


#: Returned as a note when the garment has a marker but the addon did not
#: find the breast on the body. The operator turns that into a warning, not
#: into the summary.
BUST_NO_BODY = "no bust on the body"


def bust_marker_points(settings, body_pos) -> np.ndarray:
    """Positions of the garment's markers, in world space, mirror included.

    Returns `(0,3)` when there is no marker. The mirror is on the **body's**
    axis, not on the scene's `x = 0`: a character modelled away from the
    origin would have the second marker thrown to the far side of the world.
    """
    first = settings.bust_marker
    if first is None:
        return np.zeros((0, 3), dtype=np.float64)

    pts = [np.array(first.matrix_world.translation, dtype=np.float64)]

    if settings.bust_mirror:
        axis_x = float(body_pos[:, 0].mean()) if len(body_pos) else 0.0
        pts.append(markers.mirror_x(pts[0], axis_x))
    elif settings.bust_marker_r is not None:
        pts.append(np.array(settings.bust_marker_r.matrix_world.translation,
                            dtype=np.float64))

    return np.vstack(pts)


def bust_body_points(settings, body_pos) -> np.ndarray:
    """Optional markers on the body, in world space, mirror included."""
    first = settings.bust_body_marker
    if first is None:
        return np.zeros((0, 3), dtype=np.float64)

    pts = [np.array(first.matrix_world.translation, dtype=np.float64)]
    if settings.bust_mirror:
        axis_x = float(body_pos[:, 0].mean()) if len(body_pos) else 0.0
        pts.append(markers.mirror_x(pts[0], axis_x))
    return np.vstack(pts)


def _nearest_body_vertex(body_pos, point) -> int:
    """The body vertex nearest a point. Serves the marker on the body."""
    return int(np.argmin(np.linalg.norm(body_pos - point, axis=1)))


def _bust_pairing(
    context, settings, body_pos, body_tris, body_normals, body_mesh,
    garment, gmesh, garment_pos,
):
    """`(pulled_positions, mask, region_bvh, triangles, note)`.

    Does the two things the marker promises, in this order:

    1. **Pulls** the area around the marker down to the tip of the breast.
       This is what fixes the top with the cup too high, and it is the step
       that did not exist before: region pairing on its own only swaps the
       target of the query, and a cup vertex 10 cm above the chest measures
       positive clearance against the breast, concludes it is comfortable and
       **stays where it is**.
    2. **Pairs** that same area with the bust region on the body, so the rest
       of the fit aims at the breast instead of the rib.

    With no marker, it gives everything back as it was and the fit goes on
    exactly as before. The smooth falloff weight doubles as the region mask,
    so the distance is computed once and serves both uses.
    """
    unchanged = (garment_pos, None, None, None, "")
    if not settings.use_bust:
        return unchanged

    centers = bust_marker_points(settings, body_pos)
    if len(centers) == 0:
        return unchanged

    body_mask = body_bust_mask(settings.body, body_mesh)
    manual = bust_body_points(settings, body_pos)

    if len(manual) > 0:
        # The rig has no breast bone: the user pointed at the tip by hand. A
        # little shell of vertices around each point stands in for the region.
        picked = np.zeros(len(body_pos), dtype=bool)
        for p in manual:
            picked |= np.linalg.norm(body_pos - p, axis=1) < settings.bust_radius
        if picked.any():
            body_mask = picked

    if not body_mask.any():
        return (*unchanged[:4], BUST_NO_BODY)

    axis_xy = body_pos.mean(axis=0)
    clearance = settings.offset + settings.bust_offset

    deltas = []
    keep = []
    for c in centers:
        found = markers.bust_delta(
            body_pos, body_normals, body_mask, axis_xy, c, clearance
        )
        if found is None:
            continue
        deltas.append(found[0])
        keep.append(c)

    if not deltas:
        return (*unchanged[:4], BUST_NO_BODY)

    pulled, mask = markers.pull(
        garment_pos, np.vstack(keep), np.vstack(deltas), settings.bust_radius
    )

    # The note is built BEFORE the BVH and holds even without it: the pull
    # has already happened, and hiding that from the summary would make the
    # user think the marker was ignored when the piece has just moved 10 cm.
    worst = float(max(np.linalg.norm(d) for d in deltas))
    nota = (
        f"bust: pulled {worst * 100:.1f} cm on "
        f"{int((mask > 0.5).sum())} vertices"
    )

    bvh, tri_idx = meshdata.build_region_bvh(body_pos, body_tris, body_mask)
    if bvh is None:
        return pulled, mask, None, None, nota
    return pulled, mask, bvh, tri_idx, nota


def _bust_region(
    context, settings, body_pos, body_tris, body_normals, body_mesh, garment_pos
):
    """`(mask, region_bvh, triangles)` for the weight transfer.

    Here the area is **not** measured around the marker, but around the tip
    of the breast. The reason: the transfer runs after the fit, when the cup
    has already come down, and the *Empty* has not come down with it, because
    it is the user's object and the addon does not touch the user's objects.
    Searching for the cup where the marker sits would find the shoulder.

    After the fit the cup is, by construction, right on top of the tip of the
    breast. So that is where the search starts.
    """
    if not settings.use_bust:
        return None, None, None
    if settings.bust_marker is None:
        return None, None, None

    body_mask = body_bust_mask(settings.body, body_mesh)
    manual = bust_body_points(settings, body_pos)
    if len(manual) > 0:
        picked = np.zeros(len(body_pos), dtype=bool)
        for p in manual:
            picked |= np.linalg.norm(body_pos - p, axis=1) < settings.bust_radius
        if picked.any():
            body_mask = picked
    if not body_mask.any():
        return None, None, None

    axis_xy = body_pos.mean(axis=0)
    clearance = settings.offset + settings.bust_offset

    centers = []
    for c in bust_marker_points(settings, body_pos):
        found = markers.bust_delta(
            body_pos, body_normals, body_mask, axis_xy, c, clearance
        )
        if found is not None:
            apex_i = found[1]
            centers.append(body_pos[apex_i] + body_normals[apex_i] * clearance)
    if not centers:
        return None, None, None

    mask = markers.region_weights(
        garment_pos, np.vstack(centers), settings.bust_radius
    )
    if not (mask > 0.5).any():
        return None, None, None

    bvh, tri_idx = meshdata.build_region_bvh(body_pos, body_tris, body_mask)
    if bvh is None:
        return None, None, None
    return mask, bvh, tri_idx


def _body_bvh(context, settings):
    """Builds the body's BVH in world space.

    Returns `(bvh, body_pos, body_tris, body_normals, mesh, owner)`.
    """
    body = settings.body
    mesh, matrix, owner = _eval_mesh(body, context, settings.use_evaluated_body)

    pos_local = meshdata.read_vertices(mesh)
    tris = meshdata.read_triangles(mesh)
    m = meshdata.matrix_to_np(matrix)
    pos = meshdata.transform_points(pos_local, m)
    normals = meshdata.vertex_normals(pos, tris)

    bvh = meshdata.build_bvh(pos, tris)
    return bvh, pos, tris, normals, mesh, owner


def _release(owner):
    if owner is not None:
        owner.to_mesh_clear()


def _validate(settings) -> str | None:
    if settings.body is None:
        return "Pick the body mesh."
    if settings.garment is None:
        return "Pick the garment mesh."
    if settings.body is settings.garment:
        return "Body and garment cannot be the same object."
    if settings.body.type != "MESH" or settings.garment.type != "MESH":
        return "Body and garment have to be meshes."
    if len(settings.garment.data.vertices) == 0:
        return "The garment has no vertices."
    if len(settings.body.data.vertices) == 0:
        return "The body has no vertices."
    # In edit mode the bmesh holds the data: writing to `mesh.vertices` would
    # have no effect and the result would be discarded in silence.
    if settings.garment.mode != "OBJECT":
        return "Leave edit or paint mode before fitting."
    return None


# ----------------------------------------------------- the original shape

ORIGINAL_ATTR = "drapy_original"
#: The vertex count at the time of the snapshot, kept beside it. The
#: attribute alone cannot say whether the mesh changed: Blender resizes a
#: point attribute along with the mesh, so after deleting a vertex the stored
#: shape has exactly as many entries as the mesh and looks healthy. New
#: vertices arrive holding (0, 0, 0), and restoring that collapses them onto
#: the origin.
ORIGINAL_COUNT = "drapy_original_count"


def remember_original(mesh) -> bool:
    """Store the garment's shape the first time Drapy touches it.

    Kept as a `FLOAT_VECTOR` attribute on the mesh rather than in the scene:
    it travels with the mesh through save and load, through linking and
    through a copy of the object, and it costs one attribute. A scene level
    stash would be stale the moment the user duplicated the piece.

    Returns whether it wrote anything. Called on every fit and every brush
    session, and does nothing after the first.
    """
    if mesh is None or len(mesh.vertices) == 0:
        return False
    if mesh.attributes.get(ORIGINAL_ATTR) is not None:
        return False
    attr = mesh.attributes.new(ORIGINAL_ATTR, "FLOAT_VECTOR", "POINT")
    flat = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", flat)
    attr.data.foreach_set("vector", flat)
    mesh[ORIGINAL_COUNT] = len(mesh.vertices)
    return True


def read_original(mesh):
    """The stored shape as a flat float32 array, or `None` if there is none.

    A vertex count that no longer matches means the user edited the mesh
    after the snapshot, and there is no honest way to map the old positions
    onto the new vertices. Saying so beats restoring nonsense.
    """
    if mesh is None:
        return None
    attr = mesh.attributes.get(ORIGINAL_ATTR)
    if attr is None or len(attr.data) != len(mesh.vertices):
        return None
    if mesh.get(ORIGINAL_COUNT) != len(mesh.vertices):
        return None
    flat = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    attr.data.foreach_get("vector", flat)
    return flat


def has_original(obj) -> bool:
    return (
        obj is not None
        and obj.type == "MESH"
        and obj.data.attributes.get(ORIGINAL_ATTR) is not None
    )


class DR_OT_reset_garment(Operator):
    bl_idname = "drapy.reset_garment"
    bl_label = "Reset the garment"
    bl_description = (
        "Puts the garment back to the shape it had before Drapy first "
        "touched it, so you can start the fit over from a clean piece. The "
        "snapshot is taken automatically on the first fit or the first brush "
        "stroke. Weights, modifiers and the skeleton are not touched: this "
        "only moves vertices back"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return has_original(context.scene.drapy.garment)

    def execute(self, context):
        s = context.scene.drapy
        garment = s.garment
        if garment is None:
            self.report({"ERROR"}, "Pick the garment mesh.")
            return {"CANCELLED"}
        if garment.mode != "OBJECT":
            self.report({"ERROR"}, "Leave edit or paint mode first.")
            return {"CANCELLED"}

        mesh = garment.data
        original = read_original(mesh)
        if original is None:
            if mesh.attributes.get(ORIGINAL_ATTR) is None:
                self.report(
                    {"ERROR"},
                    "There is no stored shape for this piece. Drapy takes the "
                    "snapshot on the first fit or the first brush stroke.",
                )
            else:
                self.report(
                    {"ERROR"},
                    "The stored shape has a different vertex count: the mesh "
                    "was edited after the snapshot, so it cannot be restored.",
                )
            return {"CANCELLED"}

        current = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
        mesh.vertices.foreach_get("co", current)
        moved = int(
            (np.linalg.norm(
                current.reshape(-1, 3) - original.reshape(-1, 3), axis=1
            ) > 1e-9).sum()
        )

        mesh.vertices.foreach_set("co", original)
        mesh.update()
        self.report({"INFO"}, f"Garment reset: {moved} vertex(es) put back")
        return {"FINISHED"}


# ---------------------------------------------------------------------- fit


class DR_OT_fit(Operator):
    bl_idname = "drapy.fit"
    bl_label = "Fit to body"
    bl_description = (
        "Shapes the garment onto the body: projection, rigidity, relaxation "
        "and depenetration"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return s.body is not None and s.garment is not None

    def execute(self, context):
        s = context.scene.drapy

        problem = _validate(s)
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}

        start = time.perf_counter()
        remember_original(s.garment.data)
        armature = find_armature(s.body)
        bust_note = ""

        with rest_pose(context, armature, s.use_rest_pose) as rested:
            bvh, body_pos, body_tris, body_normals, body_mesh, owner = _body_bvh(
                context, s
            )
            try:
                garment = s.garment
                gmesh = garment.data

                gm = meshdata.matrix_to_np(garment.matrix_world)
                pos_local = meshdata.read_vertices(gmesh)
                pos_world = meshdata.transform_points(pos_local, gm)
                before_world = pos_world.copy()
                tris = meshdata.read_triangles(gmesh)
                edges = meshdata.read_edges(gmesh)

                rigid = _group_weights(garment, gmesh, RIGIDITY_GROUP) if s.use_rigidity else None
                shrink = _group_weights(garment, gmesh, SHRINK_GROUP)
                pos_world, bust_mask, bust_bvh, _, bust_note = _bust_pairing(
                    context, s, body_pos, body_tris, body_normals, body_mesh,
                    garment, gmesh, pos_world,
                )

                cfg = pipeline.FitSettings(
                    offset=s.offset,
                    region_offset=s.bust_offset,
                    preserve_looseness=s.preserve_looseness,
                    tighten=s.tighten,
                    max_distance=s.max_distance,
                    normal_tolerance=s.normal_tolerance,
                    guided_rays=s.guided_rays,
                    require_face=s.require_face,
                    step=s.step,
                    iterations=s.iterations,
                    rigidity_threshold=s.rigidity_threshold,
                    rigidity_spread=s.rigidity_spread,
                    shape_match=s.shape_match,
                    shape_strength=s.shape_strength,
                    shape_rings=s.shape_rings,
                    shape_iterations=s.shape_iterations,
                    relax_method=s.relax_method,
                    arap_strength=s.arap_strength,
                    relax_iterations=s.relax_iterations,
                    stretch_stiffness=s.stretch_stiffness,
                    bend_stiffness=s.bend_stiffness,
                    stretch_min=s.stretch_min,
                    stretch_max=s.stretch_max,
                    stretch_inner=s.stretch_inner,
                    limit_fold=s.limit_fold,
                    self_collide=s.self_collide,
                    self_thickness=s.self_thickness,
                    self_strength=s.self_strength,
                    self_iterations=s.self_iterations,
                    self_edges=s.self_edges,
                    depenetrate=s.depenetrate,
                    depen_margin=s.depen_margin,
                    depen_strength=s.depen_strength,
                    depen_lower_fade=s.depen_lower_fade,
                    depen_upper_fade=s.depen_upper_fade,
                    probe_faces=s.probe_faces,
                    probe_levels=s.probe_levels,
                )

                wm = context.window_manager
                wm.progress_begin(0.0, 1.0)
                try:
                    new_world, report = pipeline.fit(
                        pos_world, tris, edges, bvh, cfg,
                        rigidity_weights=rigid,
                        shrink_weights=shrink,
                        region_mask=bust_mask,
                        region_bvh=bust_bvh,
                        progress=wm.progress_update,
                    )
                finally:
                    wm.progress_end()

                # Back into the garment's local space.
                inv = np.linalg.inv(gm)
                new_local = meshdata.transform_points(new_world, inv)

                gmesh.vertices.foreach_set("co", new_local.astype(np.float32).ravel())
                gmesh.update()

                shift = (
                    float(np.linalg.norm(new_world - before_world, axis=1).max())
                    if len(before_world) else 0.0
                )
            finally:
                _release(owner)

        elapsed = time.perf_counter() - start
        msg = (
            f"Fitted in {elapsed:.1f}s: {report.projected} vertex(es) corrected, "
            f"{report.rigid_groups} rigid cluster(s), "
            f"{report.depenetrated} depenetrated"
            + (f", {report.probed_faces} face(s) pushed off the body"
               if report.probed_faces else "")
            + (f", local shape held on {report.shape_regions} patch(es)"
               if report.shape_regions else "")
            + (", relaxed as rigid as possible"
               if s.relax_method == "arap" else "")
            + (f", {report.self_pairs} crossing(s) of the garment with itself"
               if report.self_pairs else "")
            + (f", {bust_note}" if bust_note and bust_note != BUST_NO_BODY else "")
            + (", in the rest pose" if rested else "")
        )
        self.report({"INFO"}, msg)
        # Clicking again on a piece that is already fitted looks like a
        # button that does nothing. It is not: there was nothing left to
        # correct. Say so, because silence reads as a bug.
        if shift < 1e-6:
            self.report(
                {"WARNING"},
                "Nothing moved: this piece already meets the clearance "
                "everywhere, so there was nothing to correct. To start over "
                "from the original shape use Reset the garment; to take it in "
                "further raise Tighten or Minimum clearance.",
            )
        if bust_note == BUST_NO_BODY:
            self.report(
                {"WARNING"},
                "You placed the marker on the garment, but I could not find "
                "the breast on the body: the rig has no breast bone. Put an "
                "Empty at the tip of the body's breast and pick it under "
                "Marker on the body. The bust was not pulled.",
            )
        for note in report.notes:
            self.report({"WARNING"}, note)
        return {"FINISHED"}


# --------------------------------------------------------------- weights


class DR_OT_transfer_weights(Operator):
    bl_idname = "drapy.transfer_weights"
    bl_label = "Transfer weights"
    bl_description = (
        "The garment inherits the body's skeleton and weights, smoothing "
        "only where the transfer is in doubt"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return s.body is not None and s.garment is not None

    def execute(self, context):
        s = context.scene.drapy

        problem = _validate(s)
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}

        body, garment = s.body, s.garment
        group_names = [vg.name for vg in body.vertex_groups]
        if not group_names:
            self.report({"ERROR"}, "The body has no vertex groups (weights) to transfer.")
            return {"CANCELLED"}

        start = time.perf_counter()
        armature = find_armature(body)

        # The pose matters A LOT here: with the garment in T-pose and the
        # body in A-pose, the sleeve sits far from the arm and the nearest
        # point becomes the torso, so the sleeve would inherit chest weights.
        with rest_pose(context, armature, s.use_rest_pose) as rested:
            bvh, body_pos, body_tris, body_normals, body_mesh, owner = _body_bvh(context, s)
            try:
                # The weights always come from the base mesh: the evaluated
                # mesh can have different topology (subdivision, mirror) and
                # lose the groups.
                base_mesh = body.data
                src_mesh = body_mesh
                if len(base_mesh.vertices) != len(body_mesh.vertices):
                    self.report(
                        {"WARNING"},
                        "The evaluated body has different topology from the "
                        "base mesh; using the base mesh for the weights.",
                    )
                    _release(owner)
                    owner = None
                    bm = meshdata.matrix_to_np(body.matrix_world)
                    body_pos = meshdata.transform_points(meshdata.read_vertices(base_mesh), bm)
                    body_tris = meshdata.read_triangles(base_mesh)
                    body_normals = meshdata.vertex_normals(body_pos, body_tris)
                    bvh = meshdata.build_bvh(body_pos, body_tris)
                    src_mesh = base_mesh

                bw = wmod.body_weight_matrix(base_mesh, len(group_names))

                gmesh = garment.data
                gm = meshdata.matrix_to_np(garment.matrix_world)
                gpos = meshdata.transform_points(meshdata.read_vertices(gmesh), gm)
                gtris = meshdata.read_triangles(gmesh)
                gedges = meshdata.read_edges(gmesh)
                gnormals = meshdata.vertex_normals(gpos, gtris)
                topo = meshdata.Topology(len(gpos), gedges)

                bust_mask, bust_bvh, bust_tris = _bust_region(
                    context, s, body_pos, body_tris, body_normals, src_mesh,
                    gpos,
                )

                wm = context.window_manager
                wm.progress_begin(0.0, 1.0)
                try:
                    w = wmod.transfer(
                        gpos, gnormals,
                        body_pos, body_tris, body_normals, bw,
                        bvh, topo,
                        search_distance=s.weight_search,
                        smooth_iterations=s.weight_smooth,
                        uncertainty_threshold=s.weight_uncertainty,
                        region_mask=bust_mask,
                        region_bvh=bust_bvh,
                        region_tris=bust_tris,
                    )
                finally:
                    wm.progress_end()

                w = wmod.prune(w, s.max_influences)

            finally:
                _release(owner)

        # --- write into the vertex groups ---
        for name in group_names:
            if name in garment.vertex_groups:
                garment.vertex_groups.remove(garment.vertex_groups[name])

        created = [garment.vertex_groups.new(name=n) for n in group_names]

        assigned = 0
        for col, vg in enumerate(created):
            nz = np.nonzero(w[:, col] > 1e-5)[0]
            for vi in nz:
                vg.add([int(vi)], float(w[vi, col]), "REPLACE")
            assigned += len(nz)

        # --- Armature modifier ---
        if s.add_armature:
            if armature is None:
                self.report({"WARNING"}, "No skeleton found on the body; modifier not created.")
            else:
                mod = next((m for m in garment.modifiers if m.type == "ARMATURE"), None)
                if mod is None:
                    mod = garment.modifiers.new(name="Armature", type="ARMATURE")
                mod.object = armature

        elapsed = time.perf_counter() - start
        msg = (
            f"Weights transferred in {elapsed:.1f}s: {len(group_names)} groups, "
            f"{assigned} assignments"
        )
        if rested:
            msg += ", in the rest pose. The garment now follows the skeleton"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


# ----------------------------------------------------------- helper groups


def _activate(context, obj) -> None:
    """Makes `obj` the active object and the only one selected."""
    if context.object is not None and context.object.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except RuntimeError:
            pass
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


def _ensure_group(obj, name):
    vg = obj.vertex_groups.get(name)
    if vg is None:
        vg = obj.vertex_groups.new(name=name)
    obj.vertex_groups.active_index = vg.index
    return vg


class DR_OT_make_group(Operator):
    bl_idname = "drapy.make_group"
    bl_label = "Paint rigidity"
    bl_description = "Creates the vertex group and enters weight paint mode"
    bl_options = {"REGISTER", "UNDO"}

    group: bpy.props.StringProperty(default=RIGIDITY_GROUP)  # type: ignore[valid-type]

    def execute(self, context):
        garment = context.scene.drapy.garment
        if garment is None:
            self.report({"ERROR"}, "Pick the garment first.")
            return {"CANCELLED"}

        _activate(context, garment)
        _ensure_group(garment, self.group)

        try:
            bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
        except RuntimeError as e:
            self.report({"ERROR"}, f"Could not enter paint mode: {e}")
            return {"CANCELLED"}

        self.report({"INFO"}, f"Painting '{self.group}'. Use the panel to leave.")
        return {"FINISHED"}


class DR_OT_set_mode(Operator):
    """Switches mode without making the user hunt for the viewport selector."""

    bl_idname = "drapy.set_mode"
    bl_label = "Switch mode"
    bl_options = {"REGISTER"}

    mode: bpy.props.StringProperty(default="OBJECT")  # type: ignore[valid-type]

    @classmethod
    def description(cls, context, props):
        return {
            "OBJECT": "Back to object mode",
            "EDIT": "Enter edit mode to select parts (L selects the whole piece under the cursor)",
            "WEIGHT_PAINT": "Back to weight painting",
        }.get(props.mode, "Switch mode")

    def execute(self, context):
        garment = context.scene.drapy.garment
        if garment is None:
            self.report({"ERROR"}, "Pick the garment first.")
            return {"CANCELLED"}

        if context.view_layer.objects.active is not garment:
            _activate(context, garment)

        try:
            bpy.ops.object.mode_set(mode=self.mode)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}


class DR_OT_assign_selection(Operator):
    """Marks the edit mode selection as rigid.

    This is the practical route for hard parts: in edit mode, with the cursor
    over a button or a pocket, **L** selects the whole island, and then you
    assign it. Much faster and more exact than painting by hand.
    """

    bl_idname = "drapy.assign_selection"
    bl_label = "Assign selection"
    bl_options = {"REGISTER", "UNDO"}

    clear: bpy.props.BoolProperty(default=False)  # type: ignore[valid-type]
    group: bpy.props.StringProperty(default=RIGIDITY_GROUP)  # type: ignore[valid-type]

    @classmethod
    def description(cls, context, props):
        if props.clear:
            return "Removes rigidity from the selected vertices"
        return (
            "Marks the selected vertices as rigid. "
            "Tip: in edit mode, hover the cursor over a button or a pocket "
            "and press L to select the whole piece"
        )

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj is not None and obj.type == "MESH" and obj.mode == "EDIT"

    def execute(self, context):
        garment = context.scene.drapy.garment
        obj = context.object

        if garment is not None and obj is not garment:
            self.report({"ERROR"}, "The object being edited is not the chosen garment.")
            return {"CANCELLED"}

        target = garment or obj
        _ensure_group(target, self.group)
        what = "Rigidity"

        # `vertex_group_assign` works on the edit mode selection and on the
        # active group, which `_ensure_group` has just made active.
        if self.clear:
            bpy.ops.object.vertex_group_remove_from()
            self.report({"INFO"}, f"{what}: selection removed.")
        else:
            context.scene.tool_settings.vertex_group_weight = 1.0
            bpy.ops.object.vertex_group_assign()
            self.report({"INFO"}, f"{what}: selection assigned.")
        return {"FINISHED"}


class DR_OT_clear_rigidity(Operator):
    """Zeroes a group's painting without deleting the group.

    Two weight painting traps, both seen in real use:

    * **Removing the group leaves the brush with no target.** The earlier
      version called `vertex_groups.remove()`; the user was still in paint
      mode, with no active group at all, and the next stroke had nowhere to
      land.
    * **Paint mode has an undo stack of its own.** It holds the weights as
      they were when the mode was entered and it **cannot see** what a script
      did to the groups. Clearing by script and then painting restored that
      state, so the cleared painting came back. Stepping out to object mode
      and back rebuilds that cache from the real mesh.
    """

    bl_idname = "drapy.clear_rigidity"
    bl_label = "Clear painting"
    bl_description = "Zeroes all painting of this group on the garment, keeping the group"
    bl_options = {"REGISTER", "UNDO"}

    group: bpy.props.StringProperty(default=RIGIDITY_GROUP)  # type: ignore[valid-type]

    def execute(self, context):
        garment = context.scene.drapy.garment
        if garment is None:
            self.report({"ERROR"}, "Pick the garment first.")
            return {"CANCELLED"}

        vg = _find_group(garment, self.group)
        if vg is None:
            self.report({"INFO"}, f"There was no '{self.group}' group.")
            return {"CANCELLED"}

        name = vg.name
        active = context.view_layer.objects.active is garment
        previous = garment.mode if active else "OBJECT"

        if active and previous != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            vg.remove([v.index for v in garment.data.vertices])
            garment.vertex_groups.active_index = vg.index
        finally:
            if active and previous != "OBJECT":
                bpy.ops.object.mode_set(mode=previous)

        self.report({"INFO"}, f"'{name}' cleared. You can paint from scratch.")
        return {"FINISHED"}


class DR_OT_bust_report(Operator):
    """Says what the addon sees as the bust, before fitting anything.

    Finding out after the click that the body region was never found is an
    expensive kind of surprise: the fit runs, it looks right, and the breast
    only comes through once the character is posed.
    """

    bl_idname = "drapy.bust_report"
    bl_label = "Check bust"
    bl_description = (
        "Shows which area of the garment the marker caught, where the "
        "body's breast is and how big the pull will be, before fitting"
    )
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return s.body is not None and s.garment is not None

    def execute(self, context):
        s = context.scene.drapy

        if s.bust_marker is None:
            self.report(
                {"ERROR"},
                "No marker: put an Empty at the tip of the cup on the "
                "garment and pick it under Marker.",
            )
            return {"CANCELLED"}

        bvh, body_pos, body_tris, body_normals, body_mesh, owner = _body_bvh(
            context, s
        )
        try:
            centers = bust_marker_points(s, body_pos)

            # Is the marker actually against the fabric? Left in the air,
            # the pull is computed wrong and the cup overshoots the breast.
            # Worth saying before the user clicks Dress and blames the addon.
            gm = meshdata.matrix_to_np(s.garment.matrix_world)
            gpos = meshdata.transform_points(
                meshdata.read_vertices(s.garment.data), gm
            )
            gap = float(np.min(np.linalg.norm(gpos - centers[0], axis=1)))

            mask = markers.region_weights(gpos, centers, s.bust_radius)
            n_garment = int((mask > 0.5).sum())

            names = body_bust_groups(s.body)
            manual = bust_body_points(s, body_pos)

            if not names and len(manual) == 0:
                self.report(
                    {"ERROR"},
                    "No breast found on the body: the rig has no breast "
                    "bone. Put an Empty at the tip of the BODY's breast and "
                    "pick it under Marker on the body.",
                )
                return {"CANCELLED"}

            if len(manual) > 0:
                source = "marker on the body"
                picked = np.zeros(len(body_pos), dtype=bool)
                for p in manual:
                    picked |= np.linalg.norm(body_pos - p, axis=1) < s.bust_radius
                body_mask = picked
            else:
                source = "breast bones"
                body_mask = body_bust_mask(s.body, body_mesh)

            if not body_mask.any():
                self.report({"ERROR"}, f"The body's breast ({source}) came out empty.")
                return {"CANCELLED"}

            axis_xy = body_pos.mean(axis=0)
            clearance = s.offset + s.bust_offset
            drops = []
            for c in centers:
                found = markers.bust_delta(
                    body_pos, body_normals, body_mask, axis_xy, c, clearance
                )
                if found is not None:
                    drops.append(float(np.linalg.norm(found[0])))

            # The marker in the air comes first: it is the likeliest reason
            # the radius caught nothing, and saying only "raise the Radius"
            # would send the user to make it worse instead of fixing it.
            if gap > 0.02:
                self.report(
                    {"WARNING"},
                    f"WARNING: the marker is {gap * 100:.1f} cm from the "
                    "nearest fabric. Put it against the cup. Left in the air, "
                    "the pull overshoots the breast by that same distance.",
                )

            if n_garment == 0:
                self.report(
                    {"WARNING"},
                    f"The {s.bust_radius * 100:.0f} cm radius caught no "
                    "garment vertex. Check that the marker is on the right "
                    "piece, or raise the Radius.",
                )
                return {"FINISHED"}

            msg = (
                f"{len(centers)} marker(s) · {n_garment} garment vertices · "
                f"body breast: {int(body_mask.sum())} ({source}) · "
                f"pull of {max(drops) * 100:.1f} cm"
            )
            self.report({"INFO"}, msg)
            return {"FINISHED"}
        finally:
            _release(owner)


# ------------------------------------------------------------- pose warp


class DR_OT_pose_arms(Operator):
    """Temporarily poses the body's arms into the garment's pose.

    This is for the case where the rig's **rest** pose is already the A-pose
    and the garment came in T-pose: going to rest does not help, because that
    is where the body already is. The way around it is to bring the body to
    the garment, fit, and bake the result back into the rest pose.
    """

    bl_idname = "drapy.pose_arms"
    bl_label = "Temporary arm pose"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def description(cls, context, props):
        return (
            "Rotates the arm bones to the chosen angle (0° = T-pose) so the "
            "body meets the garment. The previous pose is stored and given "
            "back after dressing. Select bones in pose mode to choose by hand "
            "which ones move"
        )

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return s.body is not None

    def execute(self, context):
        s = context.scene.drapy
        armature = find_armature(s.body)
        if armature is None:
            self.report({"ERROR"}, "The body has no skeleton.")
            return {"CANCELLED"}
        if armature.data.pose_position == "REST":
            self.report(
                {"ERROR"},
                "The skeleton is in Rest mode; switch it to Pose to pose it.",
            )
            return {"CANCELLED"}

        selected = [pb for pb in armature.pose.bones if bone_selected(pb)]
        if selected:
            bones, ax = selected, lateral_axis(s.body)
            source = "selection"
        else:
            bones, ax = detect_arm_bones(armature, s.body)
            source = "automatic detection"

        if not bones:
            if is_control_rig(armature):
                self.report(
                    {"ERROR"},
                    f"'{armature.name}' is a control rig: the deforming "
                    "bones are driven by constraints and cannot be posed "
                    "directly. Pose the arms with the rig's own controllers "
                    "and then click Dress.",
                )
            else:
                self.report(
                    {"ERROR"},
                    "No arm bones found. Select them in pose mode and try "
                    "again.",
                )
            return {"CANCELLED"}

        # A bone with a constraint is driven by another one: whatever we
        # write into its pose is overwritten, and the user sees nothing
        # happen at all.
        driven = [pb.name for pb in bones if len(pb.constraints) > 0]
        if driven:
            self.report(
                {"WARNING"},
                f"{', '.join(driven)} has a constraint; the pose may be "
                "overwritten by the controller.",
            )

        # Store the previous pose, to give it back exactly as it was.
        if not s.temp_pose:
            s.temp_pose = pose_snapshot(armature)
            s.temp_pose_armature = armature.name

        angle = np.deg2rad(s.pose_angle)
        up = Vector((0, 0, 1))
        warned = False
        moved = []

        for pb in bones:
            if _ancestor_posed(pb) and not warned:
                self.report(
                    {"WARNING"},
                    f"'{pb.name}' has a parent that is already posed; the "
                    "target may come out crooked.",
                )
                warned = True

            head = armature.matrix_world @ pb.bone.head_local
            tail = armature.matrix_world @ pb.bone.tail_local
            d = tail - head
            if d.length < 1e-6:
                continue
            d.normalize()

            side = 1.0 if d[ax] > 0 else -1.0
            target = Vector((0, 0, 0))
            target[ax] = side * np.cos(angle)
            target -= up * np.sin(angle)
            target.normalize()

            # The rotation is built in world space and converted into the
            # bone's basis: rotating on the local Y of a bone that points
            # sideways would be a twist along the arm, and nothing would rise.
            rot = d.rotation_difference(target).to_matrix()
            rest = pb.bone.matrix_local.to_3x3()
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = (
                rest.inverted() @ rot @ rest
            ).to_quaternion()
            moved.append(pb.name)

        context.view_layer.update()
        self.report(
            {"INFO"},
            f"{len(moved)} bone(s) posed at {s.pose_angle:.0f}° "
            f"({source}): {', '.join(moved)}",
        )
        return {"FINISHED"}


class DR_OT_clear_temp_pose(Operator):
    bl_idname = "drapy.clear_temp_pose"
    bl_label = "Undo temporary pose"
    bl_description = (
        "Gives the skeleton back the pose it had before the temporary one. "
        "With nothing stored, it clears the pose (the same as Alt+R / Alt+G)"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.scene.drapy.body is not None

    def execute(self, context):
        s = context.scene.drapy
        armature = find_armature(s.body)
        if armature is None:
            self.report({"ERROR"}, "The body has no skeleton.")
            return {"CANCELLED"}

        if s.temp_pose:
            n = pose_restore(armature, s.temp_pose)
            s.temp_pose = ""
            s.temp_pose_armature = ""
            msg = f"Previous pose restored ({n} bone(s))."
        else:
            identity = Matrix.Identity(4)
            n = 0
            for pb in armature.pose.bones:
                if pb.matrix_basis != identity:
                    pb.matrix_basis = identity
                    n += 1
            msg = f"Pose cleared ({n} bone(s))."

        context.view_layer.update()
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class DR_OT_bake_rest_shape(Operator):
    """Bakes the fitted garment back into the rest pose.

    This is the step a hand made quick rig is missing: without it the stored
    mesh is still in the temporary pose, and the garment throws its arms out
    again as soon as the skeleton goes back to rest.
    """

    bl_idname = "drapy.bake_rest_shape"
    bl_label = "Bake to rest pose"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def description(cls, context, props):
        return (
            "Undoes, in the mesh, the deformation the skeleton applies in "
            "the current pose, so the stored mesh is the rest pose one. "
            "Requires the weights to be transferred already"
        )

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return s.garment is not None and s.body is not None

    def execute(self, context):
        s = context.scene.drapy
        garment, body = s.garment, s.body

        if garment.mode != "OBJECT":
            self.report({"ERROR"}, "Leave edit or paint mode before baking.")
            return {"CANCELLED"}

        armature = find_armature(garment) or find_armature(body)
        if armature is None:
            self.report({"ERROR"}, "No skeleton found; transfer the weights first.")
            return {"CANCELLED"}
        if armature.data.pose_position == "REST":
            self.report(
                {"INFO"},
                "The skeleton is at Rest: the mesh is already the rest one, "
                "nothing to bake.",
            )
            return {"CANCELLED"}

        names, pose_mats, rest_mats = bone_matrices(armature)
        mesh = garment.data
        w = garment_weight_matrix(garment, mesh, names)
        if not w.any():
            self.report(
                {"ERROR"},
                "The garment has no weights from this skeleton's bones. "
                "Click 'Transfer weights' first.",
            )
            return {"CANCELLED"}

        if not is_posed(armature):
            self.report({"INFO"}, "The skeleton is in the rest pose; nothing to bake.")
            return {"CANCELLED"}

        # From the skeleton's space into the garment's local space.
        a = meshdata.matrix_to_np(armature.matrix_world)
        g = meshdata.matrix_to_np(garment.matrix_world)
        a_inv = np.linalg.inv(a)
        g_inv = np.linalg.inv(g)

        mats = posewarp.skin_matrices(pose_mats, rest_mats)
        mats = posewarp.change_space(mats, pre=a_inv @ g, post=g_inv @ a)

        verts = meshdata.read_vertices(mesh)
        blended, valid = posewarp.blend(w, mats)
        new_verts, skipped = posewarp.unskin(verts, blended, valid)

        moved = float(np.abs(new_verts - verts).max())
        mesh.vertices.foreach_set("co", new_verts.ravel())
        mesh.update()

        msg = f"Baked to the rest pose: largest correction {moved*100:.1f} cm"
        if skipped:
            msg += f"; {skipped} vertex(es) with no weight stayed put"
        self.report({"WARNING"} if skipped else {"INFO"}, msg)
        return {"FINISHED"}


class DR_OT_dress(Operator):
    """Dress: fit, transfer weights and bake into the rest pose.

    The whole sequence for the T-pose garment on an A-pose resting rig, with
    no chance of getting the order wrong, and the order matters a lot here.
    """

    bl_idname = "drapy.dress"
    bl_label = "Dress"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def description(cls, context, props):
        return (
            "Does everything in the right order with the body in the "
            "temporary pose: fits to the body, transfers the weights, bakes "
            "the mesh into the rest pose and gives the skeleton its previous "
            "pose back"
        )

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return s.body is not None and s.garment is not None

    def execute(self, context):
        s = context.scene.drapy
        armature = find_armature(s.body)
        if armature is None:
            self.report({"ERROR"}, "The body has no skeleton.")
            return {"CANCELLED"}
        if not is_posed(armature):
            self.report(
                {"ERROR"},
                "The body is not in the temporary pose. Use 'Temporary arm "
                "pose' first, or pose the skeleton by hand.",
            )
            return {"CANCELLED"}

        # Here the work happens in the current pose on purpose: that is the
        # one that matches the garment. Going to rest would do the exact
        # opposite of what was asked.
        previous = s.use_rest_pose
        s.use_rest_pose = False
        try:
            if bpy.ops.drapy.fit() != {"FINISHED"}:
                return {"CANCELLED"}
            if bpy.ops.drapy.transfer_weights() != {"FINISHED"}:
                return {"CANCELLED"}
            if bpy.ops.drapy.bake_rest_shape() != {"FINISHED"}:
                self.report({"ERROR"}, "Baking to the rest pose failed.")
                return {"CANCELLED"}
        finally:
            s.use_rest_pose = previous

        if s.temp_pose:
            bpy.ops.drapy.clear_temp_pose()

        self.report(
            {"INFO"},
            "Dressed: fitted in the temporary pose, weights transferred and "
            "mesh baked at rest. The skeleton is back in its previous pose.",
        )
        return {"FINISHED"}


# ------------------------------------------------------------------- brush


def _brush_settings(s) -> brush.BrushSettings:
    """Builds the brush options from the panel.

    The brush reads the same parameters as the automatic fit on purpose: a
    stroke has to leave the cloth where the fit would leave it, otherwise the
    piece ends up with two different clearances and the seam shows.
    """
    return brush.BrushSettings(
        radius=s.brush_radius,
        rings=s.brush_rings,
        offset=s.offset,
        max_distance=s.max_distance,
        step=s.step,
        guided_rays=s.guided_rays,
        require_face=s.require_face,
        # Not the panel's count and not 1: see BrushSettings. Three is what
        # keeps a stroke from leaving cloth turned inside out, measured.
        relax_iterations=3,
        relax_method=s.relax_method,
        arap_strength=s.arap_strength,
        stretch_stiffness=s.stretch_stiffness,
        bend_stiffness=s.bend_stiffness,
        stretch_min=s.stretch_min,
        stretch_max=s.stretch_max,
        stretch_inner=s.stretch_inner,
        limit_fold=s.limit_fold,
        depenetrate=s.depenetrate,
        depen_margin=s.depen_margin,
        depen_strength=s.depen_strength,
        tighten=0.0,
        settle_tighten=s.brush_tighten,
    )


def _same_area(a, b):
    """Whether two Area handles point at the same editor.

    Not `is`. Blender builds a fresh Python wrapper around a non ID struct on
    every single access, so `bpy.context.area is stored_area` is `False` even
    when both are the same editor, and the brush cursor was invisible for
    exactly that reason. `==` compares the underlying pointer.
    """
    if a is None or b is None:
        return False
    return a == b


def _draw_brush_banner(op):
    """A line of text in the corner saying the brush is on and how to leave.

    The status bar already carries the same words, and it was not enough: it
    is at the bottom edge of the screen, away from where the hand is, and a
    workspace that hides it hides the only sign the brush is running. The
    viewport is where the user is looking.
    """
    font = 0
    blf.size(font, 13)
    lines = [
        ("Drapy pull brush · Esc or right click to leave", (1.0, 0.6, 0.1, 1.0)),
        ("drag: pull   ·   wheel: radius"
         + ("   ·   mirror on" if op.mirror is not None else ""),
         (1.0, 1.0, 1.0, 0.75)),
    ]
    y = 34.0
    for text, colour in reversed(lines):
        blf.position(font, 22.0, y, 0.0)
        blf.color(font, *colour)
        blf.draw(font, text)
        y += 19.0


def _draw_brush_cursor(op):
    """The brush radius circle, drawn in pixels over the region.

    In pixels and not in 3D, because the circle is only there to say what the
    next stroke will catch: it does not need to follow the surface, and
    following it would hide it inside the body half the time.

    The context comes from `bpy.context` rather than one captured in `invoke`:
    the draw runs once per viewport region, and comparing the drawn area with
    the brush's own is what keeps the circle out of the other ones.
    """
    context = bpy.context
    region = context.region
    rv3d = context.region_data
    if region is None or rv3d is None or op.mouse is None:
        return
    if not _same_area(context.area, op.area):
        return

    _draw_brush_banner(op)

    center = op.pivot if op.pivot is not None else None
    radius_px = op.radius_px(context, center)
    if radius_px is None:
        return

    steps = 48
    ring = []
    for i in range(steps):
        a0 = 2.0 * math.pi * i / steps
        a1 = 2.0 * math.pi * (i + 1) / steps
        ring.append((op.mouse[0] + math.cos(a0) * radius_px,
                     op.mouse[1] + math.sin(a0) * radius_px))
        ring.append((op.mouse[0] + math.cos(a1) * radius_px,
                     op.mouse[1] + math.sin(a1) * radius_px))

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    batch = batch_for_shader(shader, "LINES", {"pos": ring})
    gpu.state.blend_set("ALPHA")
    shader.bind()
    shader.uniform_float("color", (1.0, 0.6, 0.1, 0.9) if op.dragging
                         else (1.0, 1.0, 1.0, 0.6))
    batch.draw(shader)
    gpu.state.blend_set("NONE")


class DR_OT_brush(Operator):
    """Pulls the cloth with the mouse, solving only the brushed patch."""

    bl_idname = "drapy.brush"
    bl_label = "Pull brush"
    bl_description = (
        "Drags a piece of the garment with the mouse. The solver runs only "
        "inside the brush: the rest of the piece does not move. Mouse wheel "
        "changes the radius, Esc or right click leaves"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return (
            context.area is not None
            and context.area.type == "VIEW_3D"
            and s.body is not None
            and s.garment is not None
            and s.body is not s.garment
        )

    # -------------------------------------------------------------- state

    def radius_px(self, context, center):
        """The brush radius in pixels, measured where the brush actually is."""
        region = context.region
        rv3d = context.region_data
        if center is None:
            # With nothing grabbed, measure at whatever is under the cursor,
            # at the depth of the view pivot.
            center = view3d_utils.region_2d_to_location_3d(
                region, rv3d, self.mouse, rv3d.view_location
            )
        center = Vector(center)
        right = rv3d.view_matrix.inverted().to_3x3() @ Vector((1.0, 0.0, 0.0))
        a = view3d_utils.location_3d_to_region_2d(region, rv3d, center)
        b = view3d_utils.location_3d_to_region_2d(
            region, rv3d, center + right * self.settings.radius
        )
        if a is None or b is None:
            return None
        return (b - a).length

    def ray(self, context):
        """Origin and direction of the cursor ray, in world space."""
        region = context.region
        rv3d = context.region_data
        origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, self.mouse)
        direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, self.mouse)
        return origin, direction

    def pick(self, context):
        """The point of the garment under the cursor, or `None` over nothing."""
        origin, direction = self.ray(context)
        hit = self.garment_bvh.ray_cast(origin, direction)
        return None if hit[0] is None else np.array(hit[0], dtype=np.float64)

    def plane_point(self, context):
        """Where the cursor is, at the depth of the point it grabbed.

        The drag happens on the camera plane through the grabbed point. That
        is what a 2D drag is expected to do, and it is what keeps the piece
        from leaping away when the cursor slides off the mesh.
        """
        return np.array(
            view3d_utils.region_2d_to_location_3d(
                context.region, context.region_data, self.mouse,
                Vector(self.pivot),
            ),
            dtype=np.float64,
        )

    # --------------------------------------------------------------- mesh

    def read_garment(self, context):
        g = context.scene.drapy.garment
        self.gmesh = g.data
        self.matrix = meshdata.matrix_to_np(g.matrix_world)
        self.inv_matrix = np.linalg.inv(self.matrix)
        local = meshdata.read_vertices(self.gmesh)
        self.pos = meshdata.transform_points(local, self.matrix)
        self.original = self.pos.copy()
        self.rest = self.pos.copy()
        self.tris = meshdata.read_triangles(self.gmesh)
        self.edges = meshdata.read_edges(self.gmesh)
        self.topo = meshdata.Topology(len(self.pos), self.edges)
        self.garment_bvh = meshdata.build_bvh(self.pos, self.tris)

    def write_garment(self):
        local = meshdata.transform_points(self.pos, self.inv_matrix)
        self.gmesh.vertices.foreach_set("co", local.astype(np.float32).ravel())
        self.gmesh.update()

    # ------------------------------------------------------------- events

    def invoke(self, context, event):
        s = context.scene.drapy
        problem = _validate(s)
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}

        self.settings = _brush_settings(s)
        self.area = context.area
        self.mouse = (event.mouse_region_x, event.mouse_region_y)
        self.pivot = None
        self.dragging = False
        self.strokes = 0
        self.mirror = None

        self.bvh, _, _, _, _, self.owner = _body_bvh(context, s)
        self.read_garment(context)
        remember_original(self.gmesh)
        if s.brush_mirror:
            self.mirror = brush.mirror_matrix(self.matrix)

        s.brush_running = True
        self.handler = bpy.types.SpaceView3D.draw_handler_add(
            _draw_brush_cursor, (self,), "WINDOW", "POST_PIXEL"
        )
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set(
            "Drag to pull the cloth · mouse wheel: radius · "
            "Esc: leave · Ctrl+Z afterwards: undo"
        )
        context.area.tag_redraw()
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            self.mouse = (event.mouse_region_x, event.mouse_region_y)
            if self.dragging:
                self.pull(context)
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            self.mouse = (event.mouse_region_x, event.mouse_region_y)
            grabbed = self.pick(context)
            if grabbed is None:
                # Clicking on nothing is not an error: that is how the view
                # gets rotated.
                return {"PASS_THROUGH"}
            self.pivot = grabbed
            self.dragging = True
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            if self.dragging:
                self.release(context)
            return {"RUNNING_MODAL"}

        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"} and not self.dragging:
            factor = 1.1 if event.type == "WHEELUPMOUSE" else 1.0 / 1.1
            s = context.scene.drapy
            s.brush_radius = max(0.002, min(0.5, s.brush_radius * factor))
            self.settings.radius = s.brush_radius
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            return self.finish(context)

        # Orbit and zoom keep working: fitting from a single angle is no use
        # on a closed garment.
        if event.type in {"MIDDLEMOUSE", "TRACKPADPAN", "TRACKPADZOOM"}:
            return {"PASS_THROUGH"}
        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            return {"PASS_THROUGH"}

        return {"RUNNING_MODAL"}

    # ---------------------------------------------------------------- work

    def pull(self, context):
        """One stroke: how far the mouse travelled since the last event."""
        target = self.plane_point(context)
        delta = target - self.pivot
        if float(np.linalg.norm(delta)) < 1e-6:
            return

        self.pos, _, moved = brush.stroke(
            self.pos, self.rest, self.tris, self.edges, self.topo, self.bvh,
            self.pivot, delta, self.settings, mirror=self.mirror,
        )
        # The pivot follows the mouse, not the cloth: the cloth lags behind
        # the cursor because of the solver, and following the cloth would make
        # the stroke crawl to a halt.
        self.pivot = target
        self.strokes += 1
        if moved:
            self.write_garment()

    def release(self, context):
        """Button released: let the patch settle before stopping."""
        self.dragging = False
        centres = [self.pivot]
        if self.mirror is not None:
            centres.append(brush.mirror_stroke(self.mirror, self.pivot,
                                               (0.0, 0.0, 0.0))[0])

        core = np.zeros(len(self.pos), dtype=bool)
        halo = np.zeros(len(self.pos), dtype=bool)
        for c in centres:
            c_core, c_halo = brush.patch(self.pos, self.topo, c,
                                         self.settings.radius,
                                         self.settings.rings)
            core |= c_core
            halo |= c_halo
        halo &= ~core

        # Here, and only here, the patch is pulled back onto the body. The
        # drag itself has to follow the cursor or the gesture does not read,
        # so the fitting happens when the hand lets go.
        self.pos, _ = brush.settle(
            self.pos, self.rest, self.tris, self.edges, self.topo, self.bvh,
            core, halo, self.settings,
            iterations=context.scene.drapy.brush_settle,
            tighten=self.settings.settle_tighten,
        )
        self.write_garment()
        # The mesh changed shape: the garment BVH that picks the grabbed
        # point has to keep up, or the next stroke aims at where the cloth
        # used to be.
        self.garment_bvh = meshdata.build_bvh(self.pos, self.tris)
        context.area.tag_redraw()

    def finish(self, context):
        self.cleanup(context)
        if self.strokes:
            moved = int(
                (np.linalg.norm(self.pos - self.original, axis=1) > 1e-9).sum()
            )
            self.report({"INFO"}, f"Brush: {moved} vertex(es) moved")
        return {"FINISHED"}

    def cleanup(self, context):
        # First, and not inside the `if`: the button has to go out even if
        # tearing the rest down throws, or it stays lit for the session.
        context.scene.drapy.brush_running = False
        if getattr(self, "handler", None) is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self.handler, "WINDOW")
            self.handler = None
        _release(getattr(self, "owner", None))
        self.owner = None
        context.workspace.status_text_set(None)
        if context.area is not None:
            context.area.tag_redraw()

    def cancel(self, context):
        self.cleanup(context)


CLASSES = (
    DR_OT_fit,
    DR_OT_transfer_weights,
    DR_OT_pose_arms,
    DR_OT_clear_temp_pose,
    DR_OT_bake_rest_shape,
    DR_OT_dress,
    DR_OT_make_group,
    DR_OT_set_mode,
    DR_OT_assign_selection,
    DR_OT_clear_rigidity,
    DR_OT_bust_report,
    DR_OT_brush,
    DR_OT_reset_garment,
)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
