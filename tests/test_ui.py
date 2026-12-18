"""Roda o `draw()` de cada painel em toda combinação, contra um layout dublê.

Um painel quebrado não aparece em teste nenhum dos outros: o addon registra,
os operadores rodam, a suíte fica verde — e o usuário abre a barra lateral e
vê um `AttributeError` no lugar do painel. Este teste fecha esse buraco.

Não dá para construir um `UILayout` do Python, e passar a classe como `self`
quebra em `self.layout` — as duas tentativas anteriores. O dublê aceita as
chamadas de layout e valida as duas coisas que de fato quebram na cara do
usuário: **nome de propriedade que não existe** e **id de operador que não
existe**. Além disso, qualquer erro dentro do `draw` vira falha.

Roda com o addon INSTALADO (sem `--factory-startup`), porque é assim que o
usuário o usa.
"""
import sys
import bpy, addon_utils

addon_utils.enable("drapy", default_set=False, persistent=False)

for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.mesh.primitive_cube_add(); corpo = bpy.context.active_object
bpy.ops.mesh.primitive_uv_sphere_add(); roupa = bpy.context.active_object
e = bpy.data.objects.new("M", None); bpy.context.scene.collection.objects.link(e)
bpy.context.view_layer.update()

PROBLEMAS = []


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
            PROBLEMAS.append(f"prop em objeto sem bl_rna: {name}")
            return
        if name not in rna.keys():
            PROBLEMAS.append(f"propriedade inexistente: {name}")

    def operator(self, idname, **k):
        mod, _, fn = idname.partition(".")
        if not hasattr(getattr(bpy.ops, mod, None), fn):
            PROBLEMAS.append(f"operador inexistente: {idname}")
        return FakeOp(idname)

    def operator_menu_enum(self, *a, **k):
        return FakeOp("?")

    def template_ID(self, *a, **k):
        pass


class FakePanel:
    def __init__(self):
        self.layout = FakeLayout()


s = bpy.context.scene.drapy
s.body, s.garment = corpo, roupa

from drapy import ui as _ui
n = 0
for nome in sorted(dir(_ui)):
    cls = getattr(_ui, nome)
    if not (isinstance(cls, type) and nome.startswith("DR_PT_")):
        continue
    for mirror in (True, False):
        for marcador in (e, None):
            for corpo_marcador in (e, None):
                for busto in (True, False):
                    s.bust_mirror = mirror
                    s.bust_marker = marcador
                    s.bust_body_marker = corpo_marcador
                    s.use_bust = busto
                    n += 1
                    for metodo in ("draw", "draw_header"):
                        fn = cls.__dict__.get(metodo)
                        if fn is None:
                            continue
                        try:
                            fn(FakePanel(), bpy.context)
                        except Exception as exc:   # noqa: BLE001
                            PROBLEMAS.append(
                                f"{nome}.{metodo} mirror={mirror} "
                                f"m={marcador is not None} bm={corpo_marcador is not None} "
                                f"busto={busto}: {type(exc).__name__}: {exc}"
                            )

vistos = []
for p in PROBLEMAS:
    if p not in vistos:
        vistos.append(p)
print(f"CHK {n} combinacoes de painel:", "ok" if not vistos else f"{len(vistos)} problema(s)")
for p in vistos[:12]:
    print("CHK FALHA", p)
sys.exit(1 if vistos else 0)
