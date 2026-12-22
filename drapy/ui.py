"""The sidebar panel in the 3D viewport, under the N key."""

from __future__ import annotations

import bpy
from bpy.types import Panel

from .ops import bone_selected
from .props import RIGIDITY_GROUP, SHRINK_GROUP


class DrapyPanelBase:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Drapy"


class DR_PT_main(DrapyPanelBase, Panel):
    bl_label = "Garment Fit"
    bl_idname = "DR_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.drapy

        col = layout.column(align=True)
        col.prop(s, "body", icon="OUTLINER_OB_ARMATURE")
        col.prop(s, "garment", icon="MOD_CLOTH")

        # Warnings worth seeing before running anything.
        if s.body is not None and s.body is s.garment:
            layout.label(text="Body and garment are the same object", icon="ERROR")

        # --- pose state: the number one cause of a twisted sleeve ---
        from . import ops as _ops

        armature = _ops.find_armature(s.body)
        if armature is not None:
            box = layout.box()
            posed = _ops.is_posed(armature)
            if posed:
                box.label(text=f"{armature.name}: posed", icon="ARMATURE_DATA")
                if s.use_rest_pose:
                    box.label(text="The rest pose will be used", icon="CHECKMARK")
                else:
                    box.label(text="Garment and body are in different poses", icon="ERROR")
                    box.label(text="Turn on 'rest pose' under Fit")
            else:
                box.label(text=f"{armature.name}: at rest", icon="ARMATURE_DATA")

        layout.separator()

        row = layout.row()
        row.scale_y = 1.6
        row.enabled = s.body is not None and s.garment is not None and s.body is not s.garment
        row.operator("drapy.fit", icon="MOD_SHRINKWRAP")

        # Right under the button that changes the piece, because that is
        # where someone looks after a result they did not want.
        row = layout.row()
        row.enabled = _ops.has_original(s.garment)
        row.operator("drapy.reset_garment", icon="LOOP_BACK")
        if s.garment is not None and not _ops.has_original(s.garment):
            layout.label(text="Original stored on the first fit", icon="DOT")


class DR_PT_fit(DrapyPanelBase, Panel):
    bl_label = "Fit"
    bl_parent_id = "DR_PT_main"

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        s = context.scene.drapy

        col = layout.column()
        col.prop(s, "preserve_looseness")

        sub = col.column()
        sub.active = s.preserve_looseness
        sub.prop(s, "tighten", slider=True)

        if not s.preserve_looseness:
            box = layout.box()
            box.label(text="The piece will be glued to the skin", icon="ERROR")
            box.label(text="Coats and skirts lose their drape")

        col = layout.column()
        col.prop(s, "offset")
        col.prop(s, "max_distance")
        col.prop(s, "iterations")

        col = layout.column()
        col.prop(s, "step")

        # Outside the `sub` on purpose: the face check also protects the
        # depenetration, which runs whether looseness is preserved or not.
        col.prop(s, "require_face")

        sub = col.column()
        sub.active = s.preserve_looseness
        sub.prop(s, "guided_rays")

        sub = col.column()
        sub.active = not s.preserve_looseness
        sub.prop(s, "normal_tolerance")

        col = layout.column()
        col.prop(s, "use_rest_pose")
        col.prop(s, "use_evaluated_body")


class DR_PT_pose(DrapyPanelBase, Panel):
    """For the case where the rig's rest pose is already the A-pose.

    Going to rest does not help there: that is where the body already is. The
    way around it is to bring the body to the garment, dress it, and bake the
    result into the rest pose.
    """

    bl_label = "Pose (garment in T-pose)"
    bl_parent_id = "DR_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.drapy

        from . import ops as _ops

        armature = _ops.find_armature(s.body)
        if s.body is None:
            layout.label(text="Pick the body first", icon="INFO")
            return
        if armature is None:
            layout.label(text="The body has no skeleton", icon="ERROR")
            return

        box = layout.box()
        box.label(text="Use this if the rig rests in A-pose", icon="INFO")
        box.label(text="and the garment came in T-pose.")

        layout.use_property_split = True
        layout.prop(s, "pose_angle")
        layout.use_property_split = False

        # Show BEFORE the click which bones will move: automatic detection
        # grabbed a leg once, and finding that out afterwards is no fun.
        selected = [pb.name for pb in armature.pose.bones
                    if bone_selected(pb)]
        if selected:
            layout.label(text="Selected: " + ", ".join(selected[:3])
                         + ("…" if len(selected) > 3 else ""),
                         icon="RESTRICT_SELECT_OFF")
        else:
            try:
                found, _ = _ops.detect_arm_bones(armature, s.body)
            except Exception:
                found = []
            if found:
                layout.label(text="Will move: " + ", ".join(b.name for b in found),
                             icon="BONE_DATA")
            else:
                box = layout.box()
                if _ops.is_control_rig(armature):
                    box.label(text="Control rig", icon="ERROR")
                    box.label(text="Pose the arms with the rig's")
                    box.label(text="own controllers, then click")
                    box.label(text="Dress.")
                else:
                    box.label(text="No arms found", icon="ERROR")
                    box.label(text="Select them in pose mode")

        row = layout.row(align=True)
        row.operator("drapy.pose_arms", icon="ARMATURE_DATA",
                     text="Pose arms")
        row.operator("drapy.clear_temp_pose", icon="LOOP_BACK",
                     text="Undo")

        if s.temp_pose:
            layout.label(text="Previous pose stored", icon="CHECKMARK")

        posed = _ops.is_posed(armature)
        row = layout.row()
        row.scale_y = 1.6
        row.enabled = posed and s.garment is not None
        row.operator("drapy.dress", icon="MOD_CLOTH")

        if not posed:
            layout.label(text="Pose the arms before dressing", icon="DOT")

        layout.separator()
        layout.operator("drapy.bake_rest_shape", icon="FILE_TICK",
                        text="Bake to rest only")


class DR_PT_rigidity(DrapyPanelBase, Panel):
    bl_label = "Rigidity"
    bl_parent_id = "DR_PT_main"

    def draw_header(self, context):
        self.layout.prop(context.scene.drapy, "use_rigidity", text="")

    def draw(self, context):
        layout = self.layout
        s = context.scene.drapy
        layout.active = s.use_rigidity

        garment = s.garment

        if garment is None:
            layout.label(text="Pick the garment first", icon="INFO")
            return

        from . import ops as _ops

        has_group = _ops._find_group(garment, RIGIDITY_GROUP) is not None
        mode = garment.mode if context.view_layer.objects.active is garment else None

        box = layout.box()
        box.label(text="Mark what must not deform", icon="INFO")
        box.label(text="(buckles, plates, buttons, pockets)")

        # --- edit mode: select and assign ---
        if mode == "EDIT":
            box.label(text="Hover the cursor and press L", icon="RESTRICT_SELECT_OFF")
            row = box.row(align=True)
            op = row.operator("drapy.assign_selection",
                              icon="CHECKMARK", text="Assign selection")
            op.clear, op.group = False, RIGIDITY_GROUP
            op = row.operator("drapy.assign_selection", icon="X", text="Unassign")
            op.clear, op.group = True, RIGIDITY_GROUP
            box.operator("drapy.set_mode", icon="OBJECT_DATA",
                         text="Leave edit mode").mode = "OBJECT"

        # --- painting: always with a visible way out ---
        elif mode == "WEIGHT_PAINT":
            row = box.row()
            row.alert = True
            row.scale_y = 1.3
            row.operator("drapy.set_mode", icon="OBJECT_DATA",
                         text="Leave paint mode").mode = "OBJECT"
            box.operator("drapy.set_mode", icon="EDITMODE_HLT",
                         text="Go to select (L)").mode = "EDIT"

        else:
            row = box.row(align=True)
            row.operator("drapy.set_mode", icon="EDITMODE_HLT",
                         text="Select (L)").mode = "EDIT"
            op = row.operator("drapy.make_group", icon="BRUSH_DATA", text="Paint")
            op.group = RIGIDITY_GROUP

        if has_group:
            layout.label(text=f"Group: {RIGIDITY_GROUP}", icon="GROUP_VERTEX")
            row = layout.row()
            row.alert = True
            row.operator("drapy.clear_rigidity", icon="TRASH",
                         text="Clear all painting").group = RIGIDITY_GROUP
        else:
            layout.label(text="No rigid region marked", icon="DOT")

        layout.use_property_split = True
        col = layout.column()
        col.prop(s, "rigidity_spread")
        col.prop(s, "rigidity_threshold")


class DR_PT_shape(DrapyPanelBase, Panel):
    bl_label = "Local shape"
    bl_parent_id = "DR_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        self.layout.prop(context.scene.drapy, "shape_match", text="")

    def draw(self, context):
        layout = self.layout
        s = context.scene.drapy
        layout.active = s.shape_match

        # Its own section and not a box inside Rigidity, even though the two
        # are about the same thing, because Rigidity greys itself out and
        # hides everything until a garment is picked and painted, and this
        # needs neither.
        box = layout.box()
        box.label(text="Holds the garment square", icon="INFO")
        box.label(text="(skewed sleeves, seams off line)")

        layout.use_property_split = True
        col = layout.column()
        col.prop(s, "shape_strength", slider=True)
        col.prop(s, "shape_rings")
        col.prop(s, "shape_iterations")


class DR_PT_bust(DrapyPanelBase, Panel):
    bl_label = "Bust"
    bl_parent_id = "DR_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        self.layout.prop(context.scene.drapy, "use_bust", text="")

    def draw(self, context):
        layout = self.layout
        s = context.scene.drapy
        layout.active = s.use_bust

        garment, body = s.garment, s.body
        if garment is None or body is None:
            layout.label(text="Pick body and garment first", icon="INFO")
            return

        from . import ops as _ops

        box = layout.box()
        box.label(text="Put an Empty at the tip of the cup", icon="INFO")
        box.label(text="on the GARMENT, against the fabric")

        col = layout.column()
        col.use_property_split = True
        col.prop(s, "bust_marker", text="Marker")
        col.prop(s, "bust_mirror")
        sub = col.column()
        sub.active = not s.bust_mirror
        sub.prop(s, "bust_marker_r", text="Other side")
        col.prop(s, "bust_radius")

        if s.bust_marker is None:
            layout.label(text="No marker: the bust is not pulled", icon="DOT")

        # --- what was found on the body ---
        found = _ops.body_bust_groups(body)
        if found:
            name = found[0] if len(found) == 1 else f"{found[0]} (+{len(found) - 1})"
            layout.label(text=f"Breast on the body: {name}", icon="CHECKMARK")
        elif s.bust_body_marker is not None:
            layout.label(text="Breast on the body: from the marker", icon="CHECKMARK")
        else:
            cx = layout.box()
            cx.alert = True
            cx.label(text="No breast bone in the rig", icon="ERROR")
            cx.label(text="Put an Empty on the BODY's breast")
            cx.prop(s, "bust_body_marker", text="")

        if found and s.bust_body_marker is not None:
            layout.prop(s, "bust_body_marker", text="On the body")

        if s.bust_marker is not None:
            layout.operator("drapy.bust_report", icon="VIEWZOOM", text="Check")

        layout.use_property_split = True
        layout.prop(s, "bust_offset")


class DR_PT_relax(DrapyPanelBase, Panel):
    bl_label = "Relaxation"
    bl_parent_id = "DR_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        s = context.scene.drapy

        springs = s.relax_method == "springs"

        col = layout.column()
        col.prop(s, "relax_method")
        col.prop(s, "relax_iterations")
        if springs:
            col.prop(s, "stretch_stiffness")
            col.prop(s, "bend_stiffness")
        else:
            col.prop(s, "arap_strength")
        col.prop(s, "limit_fold")

        # The band is the bulge coverage lever and it lives away from the
        # spring on purpose: confusing the two is what cost a measurement on
        # the bust. As rigid as possible has no band at all, so the box goes
        # away rather than sit there doing nothing.
        if springs:
            box = layout.box()
            box.label(text="Free edge length band")
            col = box.column()
            col.prop(s, "stretch_min")
            col.prop(s, "stretch_max")
            col.prop(s, "stretch_inner")


class DR_PT_selfcol(DrapyPanelBase, Panel):
    bl_label = "Self collision"
    bl_parent_id = "DR_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        self.layout.prop(context.scene.drapy, "self_collide", text="")

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        s = context.scene.drapy
        layout.active = s.self_collide

        col = layout.column()
        col.prop(s, "self_thickness")
        col.prop(s, "self_strength")
        col.prop(s, "self_iterations")
        col.prop(s, "self_edges")


class DR_PT_depen(DrapyPanelBase, Panel):
    bl_label = "Depenetration"
    bl_parent_id = "DR_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        self.layout.prop(context.scene.drapy, "depenetrate", text="")

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        s = context.scene.drapy
        layout.active = s.depenetrate

        col = layout.column()
        col.prop(s, "depen_margin")
        col.prop(s, "depen_strength")

        col = layout.column()
        col.prop(s, "depen_lower_fade")
        col.prop(s, "depen_upper_fade")

        layout.separator()
        col = layout.column()
        col.prop(s, "probe_faces")
        sub = col.column()
        sub.active = s.probe_faces
        sub.prop(s, "probe_levels")


class DR_PT_brush(DrapyPanelBase, Panel):
    bl_label = "Brush"
    bl_parent_id = "DR_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        s = context.scene.drapy

        row = layout.row()
        row.scale_y = 1.3
        row.enabled = (
            s.body is not None and s.garment is not None and s.body is not s.garment
        )
        # Lit while the brush has the viewport. Without it the only sign the
        # brush is running is in the viewport itself, and the panel is where
        # the user just clicked.
        row.operator("drapy.brush", icon="BRUSH_DATA", depress=s.brush_running)

        col = layout.column()
        if s.brush_running:
            col.label(text="Running. Drag to pull the cloth.", icon="CHECKMARK")
            col.label(text="Esc or right click to leave.")
        else:
            col.label(text="Drag the cloth with the mouse.")
            col.label(text="Wheel: radius. Esc or right click: leave.")

        layout.prop(s, "brush_mirror")

        layout.use_property_split = True
        col = layout.column()
        col.prop(s, "brush_radius")
        col.prop(s, "brush_tighten", slider=True)
        col.prop(s, "brush_rings")
        col.prop(s, "brush_settle")

        if s.brush_tighten <= 0.0:
            box = layout.box()
            box.label(text="The cloth stays where you drop it", icon="INFO")
            box.label(text="Raise 'Settle onto the body' to")
            box.label(text="have it lie back on the skin.")


class DR_PT_weights(DrapyPanelBase, Panel):
    bl_label = "Weights"
    bl_parent_id = "DR_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.drapy

        row = layout.row()
        row.scale_y = 1.3
        row.enabled = s.body is not None and s.garment is not None
        row.operator("drapy.transfer_weights", icon="MOD_ARMATURE")

        if s.body is not None and not s.body.vertex_groups:
            layout.label(text="The body has no weights", icon="ERROR")

        layout.use_property_split = True
        col = layout.column()
        col.prop(s, "weight_search")
        col.prop(s, "max_influences")

        col = layout.column()
        col.prop(s, "weight_smooth")
        col.prop(s, "weight_uncertainty")
        col.prop(s, "add_armature")


CLASSES = (
    DR_PT_main,
    DR_PT_fit,
    DR_PT_pose,
    DR_PT_rigidity,
    DR_PT_shape,
    DR_PT_bust,
    DR_PT_relax,
    DR_PT_selfcol,
    DR_PT_depen,
    DR_PT_brush,
    DR_PT_weights,
)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
