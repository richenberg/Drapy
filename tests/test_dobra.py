"""Passo 2b: nenhum triângulo pode inverter num passo de relaxação.

A relaxação é projeção de restrições em forma de Jacobi: as correções de todas
as arestas chegam ao mesmo tempo e são somadas. Dividir pela valência mantém o
solver estável (veja o aviso em `relax.py`), mas não impede o caso local em que
a soma das correções leva um vértice para o **outro lado** do seu próprio
triângulo. O triângulo vira do avesso, a normal inverte, e a partir dali a
restrição de dobra passa a defender a forma errada.

Medido no fixture do busto, antes desta mudança:

| configuração | invertidos durante os passos | invertidos no fim | menor área |
|---|---|---|---|
| banda (padrão) | 310 | 43 | 1,8e-06 |
| mola dura | 341 | 32 | 7,0e-06 |
| 20 iterações de relax | 1910 | 24 | 1,7e-07 |

Ou seja: acontece sempre, piora com mais iterações, e a banda do Passo 1 piora
um pouco a área mínima. Não é problema imaginário.

O remédio, na ideia do `fit_cloth.py::fold_constraints` do cvELD ShellFitBrush
(Land-Y, GPL-3.0-or-later): limitar a dobra por passo. A forma aqui é mais
simples que a de lá — em vez de restrição de diedro entre faces vizinhas, cada
passo de relaxação é **verificado**: as faces que inverteram têm seus vértices
puxados de volta por bisseção até desinverterem. É mais barato, não precisa da
tabela de pares de faces, e ataca exatamente o sintoma.

**Onde a guarda ganha, e onde ela não ganha.** Medido:

| configuração | invertidos no fim | menor área |
|---|---|---|
| padrão (4 iter de relax), solto | 43 | 1,81e-06 |
| padrão, limitado | 37 | 1,75e-06 |
| 20 iter de relax, solto | 24 | **1,66e-07** |
| 20 iter de relax, limitado | 18 | **2,20e-06** |

Na configuração padrão é praticamente empate: as inversões que sobram **não
nascem na relaxação**, e sim na projeção e na despenetração, que rodam depois
dela dentro do mesmo ciclo. O ganho de verdade está onde o problema é grande —
com muitas iterações de relaxação a menor área melhora **13 vezes**. E é
exatamente essa a configuração que o README manda usar quando a peça não cobre
um relevo ("suba Folga e Iterações"), então a guarda protege a alavanca
recomendada.

**Uma variante foi testada e descartada:** estender a guarda ao fim de cada
ciclo, e não só a cada passo de relaxação, para pegar também o que a projeção
e a despenetração torcem. Resultado medido: a área mínima melhora (6,1e-06),
mas **137 vértices passam a penetrar o corpo**, de zero. É óbvio em retrospecto
— desinverter puxa o vértice de volta por metade do caminho, e metade do
caminho de volta da despenetração é de volta para dentro. Por isso o teste
abaixo também confere que a penetração continua em zero.
"""

import sys

import numpy as np
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from drapy.core import meshdata, pipeline  # noqa: E402

import test_bust  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def penetrating(pos, bvh, tol=0.0005):
    """Quantos vértices da roupa estão dentro do corpo, com folga numérica."""
    cnt = 0
    for p in pos:
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), 1.0)
        if loc is None:
            continue
        if float(np.dot(p - np.array(loc), np.array(nrm))) < -tol:
            cnt += 1
    return cnt


def face_normals(pos, tris):
    """(normais unitárias, dobro da área) de cada triângulo."""
    n = np.cross(pos[tris[:, 1]] - pos[tris[:, 0]], pos[tris[:, 2]] - pos[tris[:, 0]])
    area2 = np.linalg.norm(n, axis=1)
    return n / np.maximum(area2, 1e-30)[:, None], area2


def main():
    if "limit_fold" not in pipeline.FitSettings.__dataclass_fields__:
        check("o limite de dobra existe em FitSettings", False,
              "(sem limit_fold — Passo 2b não implementado)")
        print("\nFALHAS:", ", ".join(FAILS))
        sys.exit(1)

    body, garment = test_bust.build()
    bpos, btris, _ = test_bust.arrays(body)
    bvh = meshdata.build_bvh(bpos, btris)
    bn = meshdata.vertex_normals(bpos, btris)
    gpos, gtris, gedges = test_bust.arrays(garment)
    mask = test_bust.bust_mask_body(body, body.data)

    n_rest, area_rest = face_normals(gpos, gtris)

    def measure(label, **kw):
        pos, _ = pipeline.fit(
            gpos.copy(), gtris, gedges, bvh,
            pipeline.FitSettings(iterations=6, **kw),
        )
        n_end, area_end = face_normals(pos, gtris)
        flipped = int((np.einsum("ij,ij->i", n_rest, n_end) < 0.0).sum())
        miss, total = test_bust.uncovered(pos, gtris, bpos, bn, mask)
        inside = penetrating(pos, bvh)
        print(f"  {label:<22}: invertidos {flipped:>4} | menor área "
              f"{area_end.min():.2e} | descoberto {miss}/{total} | "
              f"penetrando {inside}")
        return dict(flipped=flipped, area=float(area_end.min()), miss=miss,
                    total=total, inside=inside)

    # Sem as sondas dentro das faces: é o terreno em que esta guarda foi
    # medida e justificada, e continua valendo lá.
    blind = {t: measure(f"sem sondas, 20 iter, {t}", relax_iterations=20,
                        probe_faces=False, limit_fold=(t == "limitado"))
             for t in ("solto", "limitado")}
    base = {t: measure(f"padrão, {t}", limit_fold=(t == "limitado"))
            for t in ("solto", "limitado")}
    heavy = {t: measure(f"20 iter relax, {t}", relax_iterations=20,
                        limit_fold=(t == "limitado"))
             for t in ("solto", "limitado")}
    total = base["solto"]["total"]

    # --- 1. o ganho, que mora onde o problema é grande ---
    # Com 20 iterações de relaxação e sem as sondas, a área mínima ia a 1,7e-07
    # sem guarda contra 2,2e-06 com ela. É a configuração que o README manda
    # usar quando a peça não cobre um relevo, então é justamente ela que
    # precisava de proteção, e é aí que a guarda se paga.
    check(
        "sem sondas, com muitas iterações, a guarda salva a área",
        blind["limitado"]["area"] >= blind["solto"]["area"] * 5.0,
        f"({blind['limitado']['area']:.1e} contra {blind['solto']['area']:.1e}, "
        f"{blind['limitado']['area'] / blind['solto']['area']:.0f}x)",
    )
    check(
        "e não deixa mais triângulo invertido que sem ela",
        blind["limitado"]["flipped"] <= blind["solto"]["flipped"],
        f"({blind['limitado']['flipped']} contra {blind['solto']['flipped']})",
    )

    # --- 1b. com as sondas ligadas o ganho sumiu, e sumiu por um bom motivo ---
    # A guarda existia para a relaxação que esticava o pano sobre um relevo que
    # ele não conseguia cobrir: era ali que o triângulo dobrava. Com as sondas,
    # a peça cobre o relevo (0 descobertos de 2065), a relaxação não é mais
    # posta a fazer o impossível, e não sobra dobra para a guarda salvar. O
    # teste trava o fato, não a esperança: SEM guarda nenhuma, as sondas já
    # deixam a área mínima melhor do que a guarda conseguia sozinha.
    check(
        "com as sondas, mesmo sem guarda a malha fica melhor que antes",
        heavy["solto"]["area"] >= blind["limitado"]["area"],
        f"({heavy['solto']['area']:.1e} sem guarda e com sondas, contra "
        f"{blind['limitado']['area']:.1e} com guarda e sem sondas)",
    )

    # --- 2. no padrão, a honestidade: é quase empate, e não pode piorar ---
    # As inversões que sobram nascem na projeção e na despenetração, depois da
    # relaxação. A guarda não as alcança, e dizer que alcança seria mentira.
    check(
        "no padrão a guarda não piora a inversão",
        base["limitado"]["flipped"] <= base["solto"]["flipped"] * 1.10,
        f"({base['limitado']['flipped']} contra {base['solto']['flipped']} "
        f"— quase empate, e é esperado)",
    )

    # --- 3. o preço: nem cobertura, nem penetração ---
    # Puxar vértices de volta é desfazer parte da correção. Se o preço fosse a
    # peça parar de cobrir a mama, o recurso não valeria: inversão é defeito de
    # malha, mama para fora é o bug do usuário.
    for tag, got in (("padrão", base), ("20 iter", heavy)):
        # O piso absoluto é porque a cobertura agora chega a zero: sem ele,
        # um único vértice de 2065 contra nenhum reprovaria a guarda.
        check(
            f"{tag}: a guarda não estraga a cobertura",
            got["limitado"]["miss"] <= max(got["solto"]["miss"] * 1.05,
                                           total * 0.005),
            f"(limitado {got['limitado']['miss']}, solto "
            f"{got['solto']['miss']}, de {total})",
        )
    # Esta é a regressão da variante descartada: guarda no fim do CICLO leva
    # 137 vértices para dentro do corpo. A guarda por passo tem de manter zero.
    check(
        "a guarda não devolve ninguém para dentro do corpo",
        base["limitado"]["inside"] <= base["solto"]["inside"]
        and heavy["limitado"]["inside"] <= heavy["solto"]["inside"],
        f"(padrão {base['limitado']['inside']} contra "
        f"{base['solto']['inside']}; 20 iter {heavy['limitado']['inside']} "
        f"contra {heavy['solto']['inside']})",
    )

    # --- 4. ligado por padrão ---
    check("a guarda vem ligada por padrão",
          pipeline.FitSettings().limit_fold is True,
          f"({pipeline.FitSettings().limit_fold})")

    print()
    if FAILS:
        print("FALHAS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_dobra.py: tudo certo")


if __name__ == "__main__":
    main()
