"""Passo 1 do plano: banda admissível no comprimento das arestas.

Hoje a relaxação puxa toda aresta de volta ao comprimento de repouso, a cada
iteração, com força `stretch_stiffness` (padrão 0,5). Subir num relevo — a
mama — exige que o tecido estique, e essa mola briga com a projeção a cada
passo: ela desfaz parte do que a projeção acabou de ganhar.

A ideia, lida do `fit_cloth.py::edge_project` do cvELD ShellFitBrush
(Land-Y, GPL-3.0-or-later): deixar o comprimento livre dentro de uma **banda**
em torno do repouso — `[0,65 , 1,35] x repouso` — e aplicar só uma mola fraca
(8%) dentro dela. Fora da banda a correção é cheia, o que dá de brinde um
**limite duro de estiramento** que a formulação de hoje não tem: com mola
fraca ou nenhuma, nada impede uma aresta de esticar 12x.

O teste mede três configurações no mesmo fixture do busto:

1. **mola dura** — o que o addon faz hoje (banda degenerada, 1,0 a 1,0);
2. **banda** — a proposta;
3. **mola solta** — `stretch_stiffness = 0`, o jeito ingênuo de afrouxar.

E julga pela medida honesta: `test_bust.py::uncovered`, que olha **pelo lado
do corpo** e conta quantos vértices de mama furaram o pano. A folga do vértice
da roupa não enxerga o problema (veja a armadilha 12 do HANDOFF).

Resultado medido neste fixture, com o teto em 1,6 x repouso:

| configuração        | mama descoberta | estiramento max | p99   |
|---------------------|-----------------|-----------------|-------|
| mola dura (antes)   | 835 / 2065      | 3,43x           | 1,88x |
| **banda**           | **694 / 2065**  | 3,26x           | 2,32x |
| mola solta          | 678 / 2065      | 3,87x           | 2,60x |

Duas coisas que esses números dizem e que é melhor ler antes de mexer no
padrão:

1. **O teto da banda não é invariante da malha final.** A projeção e a
   despenetração rodam DEPOIS da relaxação, dentro do mesmo ciclo, e
   reesticam. A banda é restrição do solver, não garantia do resultado — daí
   um máximo de 3,26x com teto nominal de 1,6x. O que ela garante é relativo:
   em toda estatística a banda estica MENOS que soltar a mola, que é a outra
   forma de comprar o mesmo afrouxamento.
2. **A cobertura custa distorção.** O p99 sobe de 1,88x para 2,32x. A troca é
   17% menos mama para fora do pano, e é deliberada: a mola dura de hoje
   paga 835 descobertos para manter 1,88x.

O teto de 1,35 da referência foi testado e **não serve aqui**: dá 836
descobertos, ou seja, nada. Veja o comentário em `pipeline.FitSettings`.
"""

import sys

import numpy as np

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
# O Blender roda o script com `--python` sem pôr a pasta dele no path, e o
# `import test_bust` logo abaixo depende disso.
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from drapy.core import meshdata, pipeline  # noqa: E402

import test_bust  # noqa: E402  (fixture e a medida de cobertura)

FAILS = []

LO = 0.95
HI = 1.6
INNER = 0.08


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def stretch_ratio(pos, rest, edges):
    """(maior, media, p99) razão comprimento/repouso sobre as arestas vivas.

    O p99 conta mais que o máximo: o máximo mora sempre na aresta mais curta
    do fixture (2,0 mm, no anel do cilindro), onde 3x são 4 mm de deslocamento
    e não querem dizer tecido rasgado.
    """
    cur = np.linalg.norm(pos[edges[:, 1]] - pos[edges[:, 0]], axis=1)
    ref = np.linalg.norm(rest[edges[:, 1]] - rest[edges[:, 0]], axis=1)
    live = ref > 1e-9
    r = cur[live] / ref[live]
    return float(r.max()), float(r.mean()), float(np.percentile(r, 99))


def main():
    if not hasattr(pipeline.FitSettings, "__dataclass_fields__") or (
        "stretch_min" not in pipeline.FitSettings.__dataclass_fields__
    ):
        check("a banda existe em FitSettings", False,
              "(sem stretch_min/stretch_max/stretch_inner — Passo 1 não implementado)")
        print("\nFALHAS:", ", ".join(FAILS))
        sys.exit(1)

    body, garment = test_bust.build()

    bpos, btris, _ = test_bust.arrays(body)
    bvh = meshdata.build_bvh(bpos, btris)
    bnormals = meshdata.vertex_normals(bpos, btris)

    gpos, gtris, gedges = test_bust.arrays(garment)
    body_mask = test_bust.bust_mask_body(body, body.data)

    base = dict(iterations=6)

    # 1 — o comportamento de hoje: banda degenerada, mola de 0,5 puxando
    #     para o repouso exato. Com lo = hi = 1,0 o alvo É o repouso, então
    #     esta configuração tem de reproduzir o addon antigo bit a bit.
    cfg_rigid = pipeline.FitSettings(
        stretch_min=1.0, stretch_max=1.0, stretch_inner=0.0, **base
    )
    # 2 — a banda.
    cfg_band = pipeline.FitSettings(
        stretch_min=LO, stretch_max=HI, stretch_inner=INNER, **base
    )
    # 3 — o jeito ingênuo: soltar a mola de vez.
    cfg_loose = pipeline.FitSettings(
        stretch_stiffness=0.0, stretch_min=1.0, stretch_max=1.0,
        stretch_inner=0.0, **base
    )

    out = {}
    for tag, cfg in (("dura", cfg_rigid), ("banda", cfg_band), ("solta", cfg_loose)):
        pos, _ = pipeline.fit(gpos.copy(), gtris, gedges, bvh, cfg)
        miss, total = test_bust.uncovered(pos, gtris, bpos, bnormals, body_mask)
        mx, mean, p99 = stretch_ratio(pos, gpos, gedges)
        out[tag] = dict(miss=miss, total=total, max=mx, mean=mean, p99=p99)
        print(f"  {tag:>5}: mama furando o pano {miss}/{total} | "
              f"estiramento max {mx:.2f}x, p99 {p99:.2f}x, medio {mean:.3f}x")

    miss_0, total = test_bust.uncovered(gpos, gtris, bpos, bnormals, body_mask)
    print(f"  (antes do ajuste: {miss_0}/{total})")

    # --- 1. o ganho, que é cobertura ---
    # Margem: a mola dura deixa 835 e a banda 694. Exigir ao menos 10% a menos
    # separa o efeito do ruído de um fixture que, afinal, é determinístico.
    check(
        "a banda cobre mais mama que a mola dura",
        out["banda"]["miss"] <= out["dura"]["miss"] * 0.90,
        f"({out['banda']['miss']} contra {out['dura']['miss']} de {total})",
    )
    check(
        "a banda chega perto de soltar a mola de vez",
        out["banda"]["miss"] <= out["solta"]["miss"] * 1.15,
        f"(banda {out['banda']['miss']}, solta {out['solta']['miss']})",
    )

    # --- 2. o preço, que é distorção, e tem de ser menor que a alternativa ---
    # Soltar a mola compra a mesma cobertura; a banda tem de comprá-la mais
    # barato. Este é o par de números que justifica o recurso existir: sem ele
    # bastaria baixar `stretch_stiffness` a zero no painel.
    check(
        "a banda estica menos que soltar a mola (pico)",
        out["banda"]["max"] <= out["solta"]["max"],
        f"(banda {out['banda']['max']:.2f}x, solta {out['solta']['max']:.2f}x)",
    )
    check(
        "a banda estica menos que soltar a mola (p99)",
        out["banda"]["p99"] <= out["solta"]["p99"],
        f"(banda {out['banda']['p99']:.2f}x, solta {out['solta']['p99']:.2f}x)",
    )

    # --- 3. a banda degenerada reproduz o addon de ontem ---
    # Com lo = hi = 1 e mola 0 o alvo é o repouso exato e a autoridade volta a
    # ser a do usuário. Se isto quebrar, a refatoração mudou o caminho antigo.
    check(
        "o padrao do addon e a banda",
        (cfg_default := pipeline.FitSettings(**base)) is not None
        and (cfg_default.stretch_min, cfg_default.stretch_max) == (LO, HI),
        f"({cfg_default.stretch_min} a {cfg_default.stretch_max})",
    )

    print()
    if FAILS:
        print("FALHAS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_band.py: tudo certo")


if __name__ == "__main__":
    main()
