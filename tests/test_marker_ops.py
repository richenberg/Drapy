"""O marcador pelo caminho do usuário: um Empty na cena e os botões do painel.

`test_marker.py` mede a matemática; este mede a ligação com o Blender — que o
Empty é lido em espaço de mundo, que o espelho sai no eixo do corpo, que o
*Conferir* avisa quando o marcador está no ar, e que *Ajustar* de fato desce a
taça na malha salva.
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
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


class Catch:
    """Captura o que os operadores reportaram.

    Metade do que estes operadores fazem é a mensagem que devolvem: é por ela
    que o usuário sabe de quanto foi o puxão, ou que o marcador está no ar.
    Por isso o teste lê as mensagens, e não só o `{'FINISHED'}`.

    A captura tem de ser no **descritor de arquivo**. `Operator.report` é C, e
    o texto sai pelo stdout do processo, abaixo do `sys.stdout` do Python —
    então nem `contextlib.redirect_stdout` nem trocar o método resolvem.
    Trocar o método na subclasse do addon também não pega: a chamada resolve
    pelo RNA, não pela MRO. As duas tentativas falharam antes desta.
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
            for prefixo, kind in (
                ("Info: ", "INFO"),
                ("Warning: ", "WARNING"),
                ("Error: ", "ERROR"),
            ):
                if line.startswith(prefixo):
                    NOTES.append((kind, line[len(prefixo):]))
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
    """Empurra a parede para fora numa gaussiana, nas duas posições."""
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
    # `read_factory_settings` apaga a cena mas NÃO desregistra o addon: o
    # grupo de propriedades continua registrado, e registrar de novo levanta
    # "already registered as a subclass".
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
    garment.name = "Blusinha"
    mod = garment.modifiers.new(name="S", type="SUBSURF")
    mod.subdivision_type, mod.levels = "SIMPLE", 3
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bulge(garment, CUP_Z)

    return body, garment


def cup_apex(obj, z, side=+1.0):
    """`(índice, posição em mundo)` do bico da taça, de um lado.

    A altura é tomada pelo **anel mais próximo**, não pela altura pedida: com
    `SUBSURF` simples os anéis caem em alturas fixas e a altura de desenho
    quase nunca é uma delas. Procurar na altura exata não acha nada — foi o
    primeiro jeito e quebrou na hora.
    """
    cands = [v for v in obj.data.vertices if v.co.y < -0.05 and v.co.x * side > 0.0]
    if not cands:
        raise RuntimeError("fixture sem vértices na frente")
    alvo = min(cands, key=lambda v: abs(v.co.z - z)).co.z
    anel = [v for v in cands if abs(v.co.z - alvo) < 1e-4]
    bi = max(anel, key=lambda v: v.co.x**2 + v.co.y**2).index
    return bi, obj.matrix_world @ obj.data.vertices[bi].co


def add_empty(name, loc):
    e = bpy.data.objects.new(name, None)
    e.empty_display_type = "SPHERE"
    e.location = loc
    bpy.context.scene.collection.objects.link(e)
    bpy.context.view_layer.update()
    return e


def run(op):
    """Chama um operador e devolve o conjunto de retorno.

    Um operador que reporta `{'ERROR'}` faz o `bpy.ops` levantar
    `RuntimeError` em vez de devolver `{'CANCELLED'}`. Testar a recusa sem
    isto quebra o script na primeira recusa esperada.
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
    # ------------------------------------------------------- caminho feliz
    body, garment = build(with_breast_bones=True)
    cup_i, cup_world = cup_apex(garment, CUP_Z)
    mirror_i, _ = cup_apex(garment, CUP_Z, side=-1.0)
    setup(body, garment, add_empty("Bust.L", cup_world))

    with Catch() as c:
        r = run(bpy.ops.drapy.bust_report)
    check("Conferir executou", r == {"FINISHED"}, f"({c.last()[:60]})")
    check("Conferir conta os dois lados", "2 marker" in c.last(),
          f"({c.last()[:70]})")
    check("Conferir não reclama de marcador no ar", "WARNING: the marker" not in c.all())

    antes = world_z(garment, cup_i)
    with Catch() as c:
        r = run(bpy.ops.drapy.fit)
    check("Ajustar executou", r == {"FINISHED"})
    check("o resumo diz de quanto foi o puxão", "pulled" in c.last("INFO"),
          f"({c.last('INFO')[:80]})")

    depois = world_z(garment, cup_i)
    check(
        "a taça desceu na malha salva",
        antes - depois > 0.08,
        f"(z {antes:.3f} -> {depois:.3f}, desceu {(antes - depois) * 100:.1f} cm)",
    )
    check(
        "e parou perto da altura do peito",
        abs(depois - BUST_Z) < 0.06,
        f"(z {depois:.3f}, peito em {BUST_Z:.2f})",
    )

    # Compara o vértice de bico ESPELHADO, não a média de uma faixa: a faixa
    # pega várias alturas e a média não diz nada — acusava falha à toa.
    outro_z = world_z(garment, mirror_i)
    check(
        "o espelho puxou o outro lado também",
        abs(outro_z - depois) < 0.02,
        f"(bico espelhado em z {outro_z:.3f} contra {depois:.3f})",
    )

    with Catch() as c:
        r = run(bpy.ops.drapy.transfer_weights)
    check("Transferir pesos executou", r == {"FINISHED"})
    nomes = {g.name for g in garment.vertex_groups}
    check("a roupa ganhou os grupos de peito",
          {"breast.l", "breast.r"} <= nomes, f"({sorted(nomes)})")

    # --------------------------------------------- marcador posto no ar
    body, garment = build(with_breast_bones=True)
    _, cup_world = cup_apex(garment, CUP_Z)
    setup(
        body, garment,
        add_empty("Bust.Solto", (cup_world.x, cup_world.y - 0.10, cup_world.z)),
    )

    with Catch() as c:
        run(bpy.ops.drapy.bust_report)
    check(
        "Conferir avisa quando o marcador está no ar",
        "WARNING: the marker" in c.all() and "WARNING" in c.kinds(),
        f"({c.last()[-60:]})",
    )

    # ---------------------------------------- rig sem osso de peito nenhum
    body, garment = build(with_breast_bones=False)
    cup_i, cup_world = cup_apex(garment, CUP_Z)
    setup(body, garment, add_empty("Bust.L2", cup_world))

    with Catch() as c:
        r = run(bpy.ops.drapy.bust_report)
    check(
        "sem osso de peito, Conferir recusa e explica",
        r == {"CANCELLED"} and "Marker on the body" in c.all(),
        f"({c.last()[:70]})",
    )

    antes = world_z(garment, cup_i)
    with Catch() as c:
        r = run(bpy.ops.drapy.fit)
    check(
        "Ajustar ainda roda, avisando, e não puxa nada",
        r == {"FINISHED"}
        and "WARNING" in c.kinds()
        and abs(antes - world_z(garment, cup_i)) < 0.02,
        f"({c.last('WARNING')[:60]})",
    )

    # ------------------------------------ o mesmo rig, com marcador no corpo
    body, garment = build(with_breast_bones=False)
    cup_i, cup_world = cup_apex(garment, CUP_Z)
    _, alvo_world = cup_apex(body, BUST_Z)
    setup(
        body, garment,
        add_empty("Bust.L3", cup_world),
        add_empty("Peito.L", alvo_world),
    )

    with Catch() as c:
        r = run(bpy.ops.drapy.bust_report)
    check(
        "com marcador no corpo, Conferir aceita",
        r == {"FINISHED"} and "marker on the body" in c.all(),
        f"({c.last()[:80]})",
    )

    antes = world_z(garment, cup_i)
    with Catch() as c:
        r = run(bpy.ops.drapy.fit)
    depois = world_z(garment, cup_i)
    check(
        "e a taça desce igual, sem osso nenhum",
        r == {"FINISHED"} and antes - depois > 0.08,
        f"(z {antes:.3f} -> {depois:.3f})",
    )

    # ------------------------------------------------------- sem marcador
    body, garment = build(with_breast_bones=True)
    cup_i, _ = cup_apex(garment, CUP_Z)
    setup(body, garment, None)

    antes = world_z(garment, cup_i)
    with Catch() as c:
        r = run(bpy.ops.drapy.fit)
    depois = world_z(garment, cup_i)
    check(
        "sem marcador o ajuste roda e não puxa nada",
        r == {"FINISHED"}
        and abs(antes - depois) < 0.02
        and "puxão" not in c.last("INFO"),
        f"(z {antes:.3f} -> {depois:.3f})",
    )

    print()
    if FAILS:
        print("FALHAS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_marker_ops.py: tudo certo")


main()
