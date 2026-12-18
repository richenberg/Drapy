"""Painel na barra lateral (tecla N) da viewport 3D."""

from __future__ import annotations

import bpy
from bpy.types import Panel

from .props import RIGIDITY_GROUP, SHRINK_GROUP


class DrapyPanelBase:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Drapy"


class DR_PT_main(DrapyPanelBase, Panel):
    bl_label = "Ajuste de Roupa"
    bl_idname = "DR_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.drapy

        col = layout.column(align=True)
        col.prop(s, "body", icon="OUTLINER_OB_ARMATURE")
        col.prop(s, "garment", icon="MOD_CLOTH")

        # Avisos úteis antes de rodar.
        if s.body is not None and s.body is s.garment:
            layout.label(text="Corpo e roupa são o mesmo objeto", icon="ERROR")

        # --- estado da pose: a causa nº 1 de manga torta ---
        from . import ops as _ops

        armature = _ops.find_armature(s.body)
        if armature is not None:
            box = layout.box()
            posed = _ops.is_posed(armature)
            if posed:
                box.label(text=f"{armature.name}: em pose", icon="ARMATURE_DATA")
                if s.use_rest_pose:
                    box.label(text="Será usada a pose de descanso", icon="CHECKMARK")
                else:
                    box.label(text="Roupa e corpo em poses diferentes!", icon="ERROR")
                    box.label(text="Ligue 'pose de descanso' em Ajuste")
            else:
                box.label(text=f"{armature.name}: em descanso", icon="ARMATURE_DATA")

        layout.separator()

        row = layout.row()
        row.scale_y = 1.6
        row.enabled = s.body is not None and s.garment is not None and s.body is not s.garment
        row.operator("drapy.fit", icon="MOD_SHRINKWRAP")


class DR_PT_fit(DrapyPanelBase, Panel):
    bl_label = "Ajuste"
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
            box.label(text="Peça será colada à pele", icon="ERROR")
            box.label(text="Casacos e saias perdem o caimento")

        col = layout.column()
        col.prop(s, "offset")
        col.prop(s, "max_distance")
        col.prop(s, "iterations")

        col = layout.column()
        col.prop(s, "step")

        # Fora do `sub` de propósito: a validação de face também protege a
        # despenetração, que roda com folga preservada ou não.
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
    """Para o caso em que a pose de descanso do rig já é a A-pose.

    Aí não adianta ir para o descanso: é lá que o corpo já está. O caminho é
    levar o corpo até a roupa, vestir, e gravar o resultado no descanso.
    """

    bl_label = "Pose (roupa em T-pose)"
    bl_parent_id = "DR_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.drapy

        from . import ops as _ops

        armature = _ops.find_armature(s.body)
        if s.body is None:
            layout.label(text="Escolha o corpo primeiro", icon="INFO")
            return
        if armature is None:
            layout.label(text="O corpo não tem esqueleto", icon="ERROR")
            return

        box = layout.box()
        box.label(text="Use se o descanso do rig já é A-pose", icon="INFO")
        box.label(text="e a roupa veio em T-pose.")

        layout.use_property_split = True
        layout.prop(s, "pose_angle")
        layout.use_property_split = False

        # Mostra ANTES quais ossos serão mexidos: a detecção automática já
        # pegou uma perna uma vez, e descobrir isso depois do clique é ruim.
        selected = [pb.name for pb in armature.pose.bones if pb.select]
        if selected:
            layout.label(text="Seleção: " + ", ".join(selected[:3])
                         + ("…" if len(selected) > 3 else ""),
                         icon="RESTRICT_SELECT_OFF")
        else:
            try:
                found, _ = _ops.detect_arm_bones(armature, s.body)
            except Exception:
                found = []
            if found:
                layout.label(text="Vai mexer: " + ", ".join(b.name for b in found),
                             icon="BONE_DATA")
            else:
                box = layout.box()
                if _ops.is_control_rig(armature):
                    box.label(text="Rig de controle", icon="ERROR")
                    box.label(text="Pose os braços com os")
                    box.label(text="controladores do rig,")
                    box.label(text="depois clique em Vestir.")
                else:
                    box.label(text="Não achei os braços", icon="ERROR")
                    box.label(text="Selecione-os no modo de pose")

        row = layout.row(align=True)
        row.operator("drapy.pose_arms", icon="ARMATURE_DATA",
                     text="Posar braços")
        row.operator("drapy.clear_temp_pose", icon="LOOP_BACK",
                     text="Desfazer")

        if s.temp_pose:
            layout.label(text="Pose anterior guardada", icon="CHECKMARK")

        posed = _ops.is_posed(armature)
        row = layout.row()
        row.scale_y = 1.6
        row.enabled = posed and s.garment is not None
        row.operator("drapy.dress", icon="MOD_CLOTH")

        if not posed:
            layout.label(text="Pose os braços antes de vestir", icon="DOT")

        layout.separator()
        layout.operator("drapy.bake_rest_shape", icon="FILE_TICK",
                        text="Só gravar no descanso")


class DR_PT_rigidity(DrapyPanelBase, Panel):
    bl_label = "Rigidez"
    bl_parent_id = "DR_PT_main"

    def draw_header(self, context):
        self.layout.prop(context.scene.drapy, "use_rigidity", text="")

    def draw(self, context):
        layout = self.layout
        s = context.scene.drapy
        layout.active = s.use_rigidity

        garment = s.garment

        if garment is None:
            layout.label(text="Escolha a roupa primeiro", icon="INFO")
            return

        from . import ops as _ops

        has_group = _ops._find_group(garment, RIGIDITY_GROUP) is not None
        mode = garment.mode if context.view_layer.objects.active is garment else None

        box = layout.box()
        box.label(text="Marque o que não pode deformar", icon="INFO")
        box.label(text="(fivelas, placas, botões, bolsos)")

        # --- modo de edição: selecionar e marcar ---
        if mode == "EDIT":
            box.label(text="Passe o cursor e aperte L", icon="RESTRICT_SELECT_OFF")
            row = box.row(align=True)
            op = row.operator("drapy.assign_selection",
                              icon="CHECKMARK", text="Marcar seleção")
            op.clear, op.group = False, RIGIDITY_GROUP
            op = row.operator("drapy.assign_selection", icon="X", text="Desmarcar")
            op.clear, op.group = True, RIGIDITY_GROUP
            box.operator("drapy.set_mode", icon="OBJECT_DATA",
                         text="Sair do modo de edição").mode = "OBJECT"

        # --- pintura: sempre com saída visível ---
        elif mode == "WEIGHT_PAINT":
            row = box.row()
            row.alert = True
            row.scale_y = 1.3
            row.operator("drapy.set_mode", icon="OBJECT_DATA",
                         text="Sair da pintura").mode = "OBJECT"
            box.operator("drapy.set_mode", icon="EDITMODE_HLT",
                         text="Ir para seleção (L)").mode = "EDIT"

        else:
            row = box.row(align=True)
            row.operator("drapy.set_mode", icon="EDITMODE_HLT",
                         text="Selecionar (L)").mode = "EDIT"
            op = row.operator("drapy.make_group", icon="BRUSH_DATA", text="Pintar")
            op.group = RIGIDITY_GROUP

        if has_group:
            layout.label(text=f"Grupo: {RIGIDITY_GROUP}", icon="GROUP_VERTEX")
            row = layout.row()
            row.alert = True
            row.operator("drapy.clear_rigidity", icon="TRASH",
                         text="Zerar toda a pintura").group = RIGIDITY_GROUP
        else:
            layout.label(text="Nenhuma região rígida marcada", icon="DOT")

        layout.use_property_split = True
        col = layout.column()
        col.prop(s, "rigidity_spread")
        col.prop(s, "rigidity_threshold")


class DR_PT_bust(DrapyPanelBase, Panel):
    bl_label = "Busto"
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
            layout.label(text="Escolha corpo e roupa primeiro", icon="INFO")
            return

        from . import ops as _ops

        box = layout.box()
        box.label(text="Ponha um Empty no bico da taça", icon="INFO")
        box.label(text="da ROUPA, encostado no tecido")

        col = layout.column()
        col.use_property_split = True
        col.prop(s, "bust_marker", text="Marcador")
        col.prop(s, "bust_mirror")
        sub = col.column()
        sub.active = not s.bust_mirror
        sub.prop(s, "bust_marker_r", text="Outro lado")
        col.prop(s, "bust_radius")

        if s.bust_marker is None:
            layout.label(text="Sem marcador: o busto não é puxado", icon="DOT")

        # --- o que foi achado no corpo ---
        found = _ops.body_bust_groups(body)
        if found:
            nome = found[0] if len(found) == 1 else f"{found[0]} (+{len(found) - 1})"
            layout.label(text=f"Peito no corpo: {nome}", icon="CHECKMARK")
        elif s.bust_body_marker is not None:
            layout.label(text="Peito no corpo: pelo marcador", icon="CHECKMARK")
        else:
            cx = layout.box()
            cx.alert = True
            cx.label(text="Sem osso de peito no rig", icon="ERROR")
            cx.label(text="Ponha um Empty no peito do CORPO")
            cx.prop(s, "bust_body_marker", text="")

        if found and s.bust_body_marker is not None:
            layout.prop(s, "bust_body_marker", text="No corpo")

        if s.bust_marker is not None:
            layout.operator("drapy.bust_report", icon="VIEWZOOM", text="Conferir")

        layout.use_property_split = True
        layout.prop(s, "bust_offset")


class DR_PT_relax(DrapyPanelBase, Panel):
    bl_label = "Relaxação"
    bl_parent_id = "DR_PT_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        s = context.scene.drapy

        col = layout.column()
        col.prop(s, "relax_iterations")
        col.prop(s, "stretch_stiffness")
        col.prop(s, "bend_stiffness")
        col.prop(s, "limit_fold")

        # A banda é a alavanca de cobertura de relevo e vive longe da mola, de
        # propósito: confundir as duas foi o que custou medição no busto.
        box = layout.box()
        box.label(text="Banda livre de comprimento")
        col = box.column()
        col.prop(s, "stretch_min")
        col.prop(s, "stretch_max")
        col.prop(s, "stretch_inner")


class DR_PT_depen(DrapyPanelBase, Panel):
    bl_label = "Despenetração"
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


class DR_PT_brush(DrapyPanelBase, Panel):
    bl_label = "Pincel"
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
        row.operator("drapy.brush", icon="BRUSH_DATA")

        col = layout.column()
        col.label(text="Arraste o pano com o mouse.")
        col.label(text="Roda: raio. Esc: sair.")

        layout.use_property_split = True
        col = layout.column()
        col.prop(s, "brush_radius")
        col.prop(s, "brush_rings")
        col.prop(s, "brush_settle")


class DR_PT_weights(DrapyPanelBase, Panel):
    bl_label = "Pesos"
    bl_parent_id = "DR_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.drapy

        row = layout.row()
        row.scale_y = 1.3
        row.enabled = s.body is not None and s.garment is not None
        row.operator("drapy.transfer_weights", icon="MOD_ARMATURE")

        if s.body is not None and not s.body.vertex_groups:
            layout.label(text="O corpo não tem pesos", icon="ERROR")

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
    DR_PT_bust,
    DR_PT_relax,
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
