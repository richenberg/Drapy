"""Propriedades da cena, expostas no painel."""

from __future__ import annotations

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import PropertyGroup

RIGIDITY_GROUP = "Drapy_Rigidity"
SHRINK_GROUP = "Drapy_ShrinkWeight"
BUST_GROUP = "Drapy_Bust"

# O addon já se chamou "metatailor_fit" e seus grupos vinham com prefixo MT_.
# Quem pintou nessa época não pode perder o trabalho só porque o addon mudou
# de nome: os nomes antigos continuam sendo lidos, embora nunca mais escritos.
LEGACY_GROUPS = {
    RIGIDITY_GROUP: "MT_Rigidity",
    SHRINK_GROUP: "MT_ShrinkWeight",
    BUST_GROUP: "MT_Bust",
}

# Nomes de osso/grupo que indicam o busto. "chest" fica de fora de propósito:
# em muitos rigs é o osso da caixa torácica, não da mama, e incluí-lo faria a
# região pareada engolir o tronco inteiro.
BUST_WORDS = ("breast", "peito", "seio", "bust", "boob", "bosom", "mama")


def _is_mesh(self, obj):
    return obj.type == "MESH"


class DrapySettings(PropertyGroup):
    # ------------------------------------------------------------- objetos
    body: PointerProperty(
        name="Corpo",
        description=(
            "A malha do personagem, que serve de alvo. Nada nela é "
            "modificado: o addon só lê a superfície e os pesos"
        ),
        type=bpy.types.Object,
        poll=_is_mesh,
    )
    garment: PointerProperty(
        name="Roupa",
        description=(
            "A peça a ajustar. É esta malha que o addon ALTERA — "
            "faça uma cópia antes se quiser guardar o original"
        ),
        type=bpy.types.Object,
        poll=_is_mesh,
    )

    # ------------------------------------------------------------- ajuste
    preserve_looseness: BoolProperty(
        name="Preservar folga",
        description=(
            "Mantém a folga original de cada vértice: a barra solta, a frente "
            "aberta, a manga larga. DESLIGUE apenas para peças coladas à pele — "
            "desligado, o casaco vira collant"
        ),
        default=True,
    )
    tighten: FloatProperty(
        name="Apertar",
        description=(
            "Aperta a peça aos poucos, mesmo com Preservar folga ligado. "
            "0 (padrão) não aperta nada e respeita o caimento original; "
            "1 leva todo vértice até a Folga mínima, como se a folga "
            "estivesse desligada. Use valores pequenos, 0,1 a 0,3, para dar "
            "uma ajustada sem perder o desenho da peça"
        ),
        default=0.0, min=0.0, max=1.0, precision=2,
    )
    offset: FloatProperty(
        name="Folga mínima",
        description=(
            "O quanto a roupa fica afastada da pele, no mínimo. Padrão 4 mm. "
            "É o que impede a peça de achatar contra o corpo. "
            "SUBA (8 a 15 mm) se a pele aparecer através do tecido, ou se a "
            "peça tiver espessura própria. "
            "Se o problema for só no peito, não suba isto: use o painel Busto, "
            "porque ali o alvo é que está errado, não a distância até ele"
        ),
        default=0.004, min=0.0, max=0.5, step=0.01, precision=4, unit="LENGTH",
    )
    max_distance: FloatProperty(
        name="Alcance",
        description=(
            "Até que distância procurar o corpo, a partir de cada vértice da "
            "roupa. Padrão 25 cm. Vértices que não acharem corpo dentro disso "
            "ficam parados, e o relatório conta quantos foram. "
            "SUBA se a peça começar muito longe do corpo e partes dela não se "
            "mexerem. BAIXE só em último caso: para manga agarrando tronco, o "
            "remédio certo é Casar pela normal, não encurtar o alcance"
        ),
        default=0.25, min=0.001, max=10.0, precision=3, unit="LENGTH",
    )
    require_face: BoolProperty(
        name="Exigir face real",
        description=(
            "Antes de empurrar um vértice, confirma com um raio que existe "
            "face do corpo na direção da correção. Ligado por padrão. "
            "Protege contra BORDA ABERTA na malha do corpo: num torso cortado "
            "na cintura, o ponto mais próximo de um vértice logo acima do "
            "corte é o aro, e a normal do aro diz que o vértice está 30 cm "
            "DENTRO do corpo — a correção então o teleporta para longe. "
            "Em malha fechada não muda nada, medido: diferença 0,0 m, e "
            "custa cerca de 2% do tempo numa casca de 12 mil vértices. "
            "DESLIGUE só se o corpo for fechado e você quiser esses 2% de "
            "volta"
        ),
        default=True,
    )
    guided_rays: BoolProperty(
        name="Casar pela normal",
        description=(
            "Decide COM QUE PARTE DO CORPO cada vértice casa lançando um raio "
            "para dentro da peça, na direção oposta à normal dela, em vez de "
            "pegar o ponto do corpo mais próximo. Ligado por padrão. "
            "Na axila e no colo o vértice fica entre duas superfícies viradas "
            "uma para a outra: a manga fica entre o braço e o tronco, e se o "
            "tronco estiver mais perto, a correção empurra a manga para dentro "
            "do braço. A normal da peça sabe a resposta, porque o corpo que ela "
            "veste está do lado de dentro dela. "
            "DESLIGUE se o ajuste estiver lento demais (custa cerca de 10%) ou "
            "se a peça tiver normais invertidas — aí a guia aponta para o lado "
            "errado e é melhor o ponto mais próximo. "
            "Só tem efeito com Preservar folga LIGADO"
        ),
        default=True,
    )
    normal_tolerance: FloatProperty(
        name="Tolerância de normal",
        description=(
            "O quanto a normal da roupa e a do corpo precisam concordar para o "
            "acerto valer, como cosseno: 0 aceita tudo até 90°, 1 exige "
            "direções idênticas, -1 aceita qualquer coisa. "
            "SUBA (0,3 a 0,5) se as costas da peça estiverem agarrando o peito "
            "ou a frente agarrando as costas. "
            "Só tem efeito com Preservar folga DESLIGADO"
        ),
        default=0.0, min=-1.0, max=1.0, precision=2,
    )
    step: FloatProperty(
        name="Passo",
        description=(
            "Quanto do caminho até o alvo percorrer em cada iteração. Padrão "
            "0,6. Avançar por partes deixa a relaxação acompanhar e evita que "
            "a malha se dobre sobre si mesma. "
            "BAIXE (0,3) se a peça estiver embolando ou criando vincos "
            "estranhos; suba só se o ajuste estiver ficando a meio caminho"
        ),
        default=0.6, min=0.05, max=1.0, precision=2,
    )
    iterations: IntProperty(
        name="Iterações",
        description=(
            "Quantas vezes repetir o ciclo completo: projetar, aplicar "
            "rigidez, relaxar e despenetrar. Padrão 6. "
            "SUBA (10 a 15) se sobrar penetração ou a peça não tiver chegado "
            "ao corpo. Cada iteração custa tempo quase linear: dobrar o "
            "número dobra a espera"
        ),
        default=6, min=1, max=60,
    )

    # ------------------------------------------------------------- rigidez
    use_rigidity: BoolProperty(
        name="Usar rigidez",
        description=(
            f"Lê o grupo de vértices '{RIGIDITY_GROUP}' da roupa. O que você "
            "pintar ali se move como peça sólida — gira e desloca, mas não "
            "deforma nem muda de tamanho. É para fivela, botão, placa e "
            "bolso, que derreteriam num shrinkwrap comum"
        ),
        default=True,
    )
    rigidity_spread: IntProperty(
        name="Espalhar",
        description=(
            "Expande a região rígida por tantos anéis de vértices ao redor do "
            "que você pintou, com queda suave. Padrão 0, não espalha. "
            "SUBA (2 a 4) quando a borda da peça dura estiver enrugando: o "
            "tecido logo em volta precisa de uma transição"
        ),
        default=0, min=0, max=20,
    )
    rigidity_threshold: FloatProperty(
        name="Limiar",
        description=(
            "Peso mínimo para um vértice contar como rígido. Padrão 0,05. "
            "Vértices rígidos conectados formam um conglomerado, que se move "
            "inteiro como peça sólida. "
            "SUBA se a pintura fraca das bordas estiver grudando peças duras "
            "vizinhas num bloco só"
        ),
        default=0.05, min=0.0, max=1.0, precision=3,
    )

    # ---------------------------------------------------------- relaxação
    relax_iterations: IntProperty(
        name="Iterações",
        description=(
            "Passadas de relaxação dentro de CADA ciclo de ajuste. Padrão 4. "
            "A relaxação redistribui a malha depois que a projeção a puxou. "
            "SUBA se os triângulos estiverem esticados ou amontoados; 0 "
            "desliga e costuma deixar a peça rasgada visualmente"
        ),
        default=4, min=0, max=40,
    )
    stretch_stiffness: FloatProperty(
        name="Estiramento",
        description=(
            "Força da mola de comprimento das arestas DENTRO da banda livre. "
            "Padrão 0,5. Quem sai da banda volta com força total, sempre — "
            "este controle não afeta isso. "
            "Para deixar a peça cobrir uma saliência use 'Esticar até', não "
            "este: medido, baixar esta força a zero cobre tanto quanto a banda "
            "mas distorce mais (pico 3,87x contra 3,26x)"
        ),
        default=0.5, min=0.0, max=1.0, precision=2,
    )
    limit_fold: BoolProperty(
        name="Impedir inversão",
        description=(
            "Verifica cada passo de relaxação e desfaz, só nos triângulos "
            "culpados, a parte da correção que virou o triângulo do avesso. "
            "Ligado por padrão. Quando um triângulo inverte, a rigidez de "
            "dobra passa a defender a forma errada dali em diante. "
            "No padrão de 4 iterações é quase empate (37 triângulos "
            "invertidos contra 43), porque as inversões que sobram nascem na "
            "projeção, não aqui; com 20 iterações de relaxação a menor área de "
            "triângulo melhora 13 vezes. Ou seja: é a proteção de quem subiu "
            "as Iterações para cobrir um relevo. Custa 6% do tempo em 24 mil "
            "vértices. "
            "DESLIGUE só para medir o efeito dela, ou se precisar desses 6%"
        ),
        default=True,
    )
    stretch_min: FloatProperty(
        name="Encolher até",
        description=(
            "Piso da banda livre de comprimento das arestas, em múltiplos do "
            "original. Padrão 0,95: quase nenhuma folga para ENCOLHER, de "
            "propósito. Quem compra cobertura de relevo é o teto; soltar o "
            "piso só deixou triângulo colapsar (medido: com 0,65 uma aresta "
            "encolheu a 0,10 do original, contra 0,34 com 0,95). "
            "BAIXE se a peça precisar franzir numa cintura ou num punho; "
            "SUBA se o tecido estiver amontoando em vez de assentar"
        ),
        default=0.95, min=0.1, max=1.0, precision=2,
    )
    stretch_max: FloatProperty(
        name="Esticar até",
        description=(
            "Teto da banda livre de comprimento das arestas, em múltiplos do "
            "original. Padrão 1,6 (pode esticar 60%). É esta a alavanca de "
            "COBERTURA de relevo: medido no busto, 1,35 não descobre mama "
            "nenhuma a menos que a mola dura, e 1,6 derruba de 835 para 694. "
            "SUBA se a peça não estiver conseguindo subir por cima de um "
            "relevo; BAIXE se os triângulos estiverem esticados e o tecido "
            "afinando. Acima de 1,6 a cobertura não melhorou mais nos testes"
        ),
        default=1.6, min=1.0, max=4.0, precision=2,
    )
    stretch_inner: FloatProperty(
        name="Mola na banda",
        description=(
            "O quanto a aresta ainda é puxada de volta ao comprimento "
            "original enquanto está DENTRO da banda. Padrão 0,08 — fraca de "
            "propósito, só para a malha não derivar. "
            "SUBA se a malha estiver ficando irregular em região sem relevo; "
            "0 solta completamente dentro da banda"
        ),
        default=0.08, min=0.0, max=1.0, precision=2,
    )
    bend_stiffness: FloatProperty(
        name="Dobra",
        description=(
            "Força com que a curvatura original de cada região é preservada. "
            "Padrão 0,15. Segura o vinco e o caimento. "
            "SUBA se a superfície estiver ondulando ou enrugando sozinha; "
            "BAIXE se a peça estiver dura demais para acompanhar o corpo"
        ),
        default=0.15, min=0.0, max=1.0, precision=2,
    )

    # -------------------------------------------------------- busto pareado
    use_bust: BoolProperty(
        name="Parear busto",
        description=(
            "Liga a região do busto da roupa à do corpo. Sem isso, um vértice "
            "sobre o seio acha como ponto mais próximo a costela logo abaixo e "
            "assenta ali — e a mama fica para fora do tecido"
        ),
        default=True,
    )
    bust_marker: PointerProperty(
        name="Marcador",
        description=(
            "Um Empty posto no bico da taça da ROUPA, onde ela está hoje. É "
            "daí que o addon tira duas coisas: que área da peça é a taça (um "
            "Raio em volta do marcador) e para onde ela tem de ir (o bico do "
            "peito da personagem). "
            "Encoste o marcador no tecido — com snap à superfície, se puder. "
            "Pôr o marcador no ar, a alguns centímetros do pano, desloca a "
            "taça junto e ela passa do peito"
        ),
        type=bpy.types.Object,
    )
    bust_mirror: BoolProperty(
        name="Espelhar",
        description=(
            "Dá o marcador do outro lado sozinho, refletido no eixo do corpo. "
            "Com isso você coloca um só. "
            "O espelho é no eixo do CORPO, não no x=0 da cena, para o "
            "personagem poder estar fora da origem. "
            "DESLIGUE para um peito assimétrico, e ponha o segundo marcador "
            "à mão em Marcador do outro lado"
        ),
        default=True,
    )
    bust_marker_r: PointerProperty(
        name="Marcador do outro lado",
        description=(
            "O segundo marcador, para quando Espelhar está desligado. Só é "
            "usado nesse caso"
        ),
        type=bpy.types.Object,
    )
    bust_radius: FloatProperty(
        name="Raio",
        description=(
            "Que pedaço da roupa o marcador pega em volta dele. Padrão 8 cm. "
            "Perto do marcador o tecido é puxado inteiro e vai soltando até a "
            "borda, sem deixar vinco. "
            "SUBA se só o bico da taça descer e o resto ficar para trás. "
            "BAIXE se a peça estiver sendo puxada muito além do peito — ombro, "
            "barriga. O botão Conferir diz quantos vértices entraram"
        ),
        default=0.08, min=0.005, max=0.5, precision=3, unit="LENGTH",
    )
    bust_body_marker: PointerProperty(
        name="Marcador no corpo",
        description=(
            "Opcional, e quase sempre desnecessário: um Empty no bico do peito "
            "do CORPO. Só serve quando o rig não tem osso de peito "
            "(breast, peito, seio, bust…) e por isso o addon não acha o alvo "
            "sozinho. O botão Conferir avisa quando esse é o caso. "
            "Com Espelhar ligado, este também é espelhado"
        ),
        type=bpy.types.Object,
    )
    bust_offset: FloatProperty(
        name="Folga no busto",
        description=(
            "Folga a MAIS que o resto da peça, só nos vértices marcados como "
            "busto. Padrão 6 mm, somados à Folga mínima — com os dois no "
            "padrão, a taça fica a 10 mm da pele e o resto a 4 mm. "
            "Vale tanto na projeção quanto na despenetração. "
            "SUBA se o bico do seio ainda marcar através do tecido"
        ),
        default=0.006, min=0.0, max=0.1, precision=4, unit="LENGTH",
    )

    # ------------------------------------------------------ despenetração
    depenetrate: BoolProperty(
        name="Despenetrar",
        description=(
            "Última etapa de cada ciclo: empurra para fora todo vértice que "
            "ficou do lado de dentro da pele. É a rede de segurança contra "
            "axila, virilha e vincos. Desligar quase sempre deixa penetração "
            "para trás"
        ),
        default=True,
    )
    depen_margin: FloatProperty(
        name="Margem",
        description=(
            "A que distância da pele parar o vértice que foi empurrado para "
            "fora. Padrão 2 mm. "
            "Ande junto com a Folga mínima: subir só a folga não adianta "
            "muito, porque esta etapa roda por último e traz o vértice de "
            "volta para a margem. Para uma peça com espessura, 5 mm"
        ),
        default=0.002, min=0.0, max=0.5, precision=4, unit="LENGTH",
    )
    depen_strength: FloatProperty(
        name="Força",
        description=(
            "Que fração da correção aplicar por ciclo. Padrão 1, corrige tudo "
            "de uma vez. "
            "BAIXE (0,3 a 0,5) se a peça estiver pulando ou tremendo entre "
            "iterações; aí ela converge mais devagar, porém mais estável"
        ),
        default=1.0, min=0.0, max=1.0, precision=2,
    )
    depen_lower_fade: FloatProperty(
        name="Atenuar embaixo",
        description=(
            "Desliga a despenetração aos poucos na faixa de baixo da peça, "
            "como fração da altura dela. 0,1 = os 10% inferiores. Padrão 0. "
            "SUBA para barras, punhos e canos de bota não serem inflados para "
            "fora do tornozelo"
        ),
        default=0.0, min=0.0, max=0.5, precision=2,
    )
    depen_upper_fade: FloatProperty(
        name="Atenuar em cima",
        description=(
            "O mesmo, na faixa de cima da peça: 0,1 = os 10% superiores. "
            "Padrão 0. Útil para gola e cavas. "
            "CUIDADO num top curto: ali o peito está na faixa de cima, e "
            "atenuar faz a mama atravessar o tecido"
        ),
        default=0.0, min=0.0, max=0.5, precision=2,
    )

    # ------------------------------------------------------------- pesos
    weight_search: FloatProperty(
        name="Alcance",
        description=(
            "Até que distância procurar a pele para copiar os pesos dela. "
            "Padrão 10 cm. Um vértice que não achar corpo nesse raio fica sem "
            "peso nenhum e não acompanha o esqueleto. "
            "SUBA se partes da roupa ficarem paradas quando o corpo se move"
        ),
        default=0.1, min=0.001, max=5.0, precision=3, unit="LENGTH",
    )
    weight_smooth: IntProperty(
        name="Suavização",
        description=(
            "Passadas de suavização, aplicadas SÓ onde a transferência ficou "
            "em dúvida. Padrão 6. "
            "SUBA se aparecerem costuras ou vincos duros ao animar; "
            "BAIXE se a roupa estiver mole demais em regiões de detalhe, como "
            "dedos ou o contorno do seio"
        ),
        default=6, min=0, max=40,
    )
    weight_uncertainty: FloatProperty(
        name="Limiar de dúvida",
        description=(
            "A partir de que nível de incerteza suavizar. Padrão 0,35. "
            "A incerteza vem de normais divergentes, distância até a pele e "
            "discordância com os vizinhos. "
            "MENOR suaviza mais área; MAIOR preserva mais definição e só "
            "mexe no que está realmente duvidoso"
        ),
        default=0.35, min=0.0, max=1.0, precision=2,
    )
    max_influences: IntProperty(
        name="Ossos por vértice",
        description=(
            "Quantos ossos no máximo podem influenciar cada vértice; o resto "
            "é descartado e os que ficam são renormalizados. Padrão 4, que é "
            "o que motores de jogo costumam aceitar. "
            "SUBA para 8 se for ficar só no Blender e notar perda de "
            "qualidade em ombro ou quadril. 0 não poda nada"
        ),
        default=4, min=0, max=16,
    )
    add_armature: BoolProperty(
        name="Adicionar modificador",
        description=(
            "Cria o modificador Armature na roupa apontando para o esqueleto "
            "do corpo, se ainda não houver um. Sem ele a roupa tem os pesos "
            "mas não segue o esqueleto: fica parada no espaço"
        ),
        default=True,
    )

    # ------------------------------------------------------------- pincel
    brush_radius: FloatProperty(
        name="Raio do pincel",
        description=(
            "Tamanho da área que uma pincelada agarra, em metros. Dentro do "
            "pincel o pano acompanha o mouse inteiro; na borda ele não "
            "acompanha nada, com uma passagem suave entre os dois. Também se "
            "muda com a roda do mouse durante a pincelada"
        ),
        default=0.06, min=0.002, max=0.5, step=0.1, precision=3, unit="LENGTH",
    )
    brush_rings: IntProperty(
        name="Anéis de folga",
        description=(
            "Quantos anéis de vértices além do pincel entram na conta. São "
            "eles que recebem o estiramento da pincelada: com zero, o pano "
            "esticado para na borda do pincel e a emenda aparece. Mais anéis "
            "deixam a pincelada mais macia e um pouco mais cara"
        ),
        default=2, min=0, max=8,
    )
    brush_settle: IntProperty(
        name="Assentar ao soltar",
        description=(
            "Iterações do solver rodadas quando o botão do mouse é solto. "
            "Durante o arrasto roda uma por evento, para o pincel acompanhar "
            "a mão; ao soltar vale gastar mais e deixar o pedaço descansar"
        ),
        default=8, min=1, max=40,
    )

    # -------------------------------------------------------------- geral
    use_rest_pose: BoolProperty(
        name="Trabalhar na pose de descanso",
        description=(
            "Coloca o esqueleto em pose de descanso durante o ajuste e a "
            "transferência de pesos, e devolve a pose no fim. Use quando a "
            "roupa foi modelada numa pose diferente da atual do corpo — por "
            "exemplo roupa em T-pose e corpo em A-pose. Sem isso, a manga "
            "fica longe do braço e os pesos vêm do tronco"
        ),
        default=True,
    )
    pose_angle: FloatProperty(
        name="Ângulo dos braços",
        description=(
            "Ângulo dos braços abaixo da horizontal na pose temporária. "
            "0° = T-pose, que é como a maioria das roupas vem modelada"
        ),
        # Em graus, não em radianos: o valor é lido direto pelo operador.
        default=0.0, min=-30.0, max=90.0, step=100, precision=0,
    )
    temp_pose: StringProperty(
        name="Pose guardada",
        description="Pose do esqueleto antes da pose temporária, para devolvê-la depois",
        default="",
        options={"HIDDEN"},
    )
    temp_pose_armature: StringProperty(
        name="Esqueleto da pose guardada",
        default="",
        options={"HIDDEN"},
    )
    use_evaluated_body: BoolProperty(
        name="Corpo com modificadores",
        description=(
            "Ajusta ao corpo como ele APARECE na tela, com modificadores, "
            "shape keys e pose aplicados. Ligado é quase sempre o certo: é "
            "esse o corpo que o espectador vê. "
            "Desligue só para mirar a malha base, antes dos modificadores — "
            "com um shape key de peito ativo, por exemplo, desligar faz a "
            "roupa ser ajustada ao busto menor e depois ser atravessada"
        ),
        default=True,
    )


CLASSES = (DrapySettings,)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.drapy = PointerProperty(type=DrapySettings)


def unregister():
    del bpy.types.Scene.drapy
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
