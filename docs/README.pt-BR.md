# Drapy

Addon de Blender que ajusta roupas 3D ao corpo de um personagem. Roda
**inteiramente local** — sem login, sem rede, sem conta.

O núcleo reproduz o pipeline do METATAILOR, a ferramenta comercial que serviu
de referência. METATAILOR, neste documento, é sempre esse produto de terceiros;
o addon é o Drapy.

Testado em **Blender 5.1.1** (Python 3.13, numpy 2.3).

## Instalação

Do Blender 4.2 pra cima instala como extensão, a partir de um zip:

```bash
bash tools/build_extension.sh
```

Isso escreve `dist/drapy-0.1.1.zip`, que você arrasta pra janela do Blender ou
escolhe em `Editar > Preferências > Add-ons > Instalar do disco`. Quem monta o
zip é o próprio Blender, então um manifesto que a plataforma de extensões
recusaria é recusado aqui antes.

O outro caminho, e o que se usa enquanto edita o código, é a cópia pra pasta de
addons. Já instalado em:

```
%APPDATA%\Blender Foundation\Blender\5.1\scripts\addons\drapy
```

Habilite em `Editar > Preferências > Add-ons`, procurando por "Drapy".
O painel aparece na viewport 3D, barra lateral (tecla **N**), aba
**Drapy**.

## Como usar

1. Escolha **Corpo** (a malha do personagem) e **Roupa** (a peça a ajustar).
2. Opcional, em *Rigidez*, marque o que **não** pode deformar — botões,
   fivelas, bolsos, placas. Dois caminhos:
   - **Selecionar (L)** — entra no modo de edição; passe o cursor sobre a
     peça dura e aperte **L** para selecionar a ilha inteira, depois
     **Marcar seleção**. É o jeito rápido e exato.
   - **Pintar** — pincel de pesos, para regiões com transição suave.
     O botão **Sair da pintura** fica visível no painel.
   - **Zerar toda a pintura** limpa o grupo e recomeça do zero. Ele zera
     o grupo em vez de removê-lo, e sai do modo de pintura por um
     instante: sem isso o pincel fica sem grupo ativo, e a pilha de
     desfazer própria da pintura devolve o que você acabou de apagar.
3. Se a peça cobre o peito, abra *Busto* e marque a taça — mesmos dois
   caminhos da rigidez. O lado do corpo o addon acha sozinho pelos ossos de
   peito do rig; **Conferir** mostra o que ele achou antes de você ajustar.
   Sem isso a mama tende a atravessar o tecido, e o porquê está em
   [Regiões pareadas](#regiões-pareadas--o-busto).
4. Clique em **Ajustar ao corpo**.
5. Em *Pesos*, clique em **Transferir pesos** para a roupa herdar o esqueleto.

### Roupa em T-pose, corpo em A-pose

**Não ajuste a roupa à mão antes.** Se o corpo está posado (A-pose) e a roupa
veio em T-pose, a manga fica longe do braço: o ponto mais próximo do corpo
vira o **tronco**, a manga herda os pesos do peito e deixa de acompanhar o
braço. Pior, o que for ajustado contra a pele já posada é girado **de novo**
pelo modificador Armature — a peça é deformada duas vezes.

Há **dois casos diferentes**, e a solução de um não serve para o outro.

#### Caso 1 — o descanso do rig é T-pose, o corpo está posado em A-pose

A opção **Usar pose de descanso** (ligada por padrão) resolve sozinha:
durante o ajuste e a transferência o esqueleto volta para `REST`, roupa e
corpo coincidem em T-pose, e a pose original é devolvida intacta no fim.
Depois é o próprio modificador Armature que leva a roupa para a A-pose.

#### Caso 2 — o descanso do rig **já é** a A-pose

Aqui ir para a pose de descanso não ajuda em nada: é lá que o corpo já está.
O descompasso está na **malha** da roupa, não na pose. O caminho é o inverso,
e é o que o painel *Pose (roupa em T-pose)* faz:

1. **Posar braços** — leva o corpo temporariamente até a roupa (0° = T-pose).
   Os ossos são achados por geometria, não por nome, e os nomes escolhidos
   aparecem no relatório; selecione ossos no modo de pose para mandar você
   mesmo. A pose anterior fica guardada.
2. **Vestir** — ajusta, transfere os pesos, **grava a malha na pose de
   descanso** e devolve a pose anterior do esqueleto.

O passo 2 é o que falta num quick rig feito à mão. Sem ele a peça parece
certa na tela, mas a malha guardada continua em T-pose: assim que o esqueleto
volta ao descanso, a roupa abre os braços de novo. O botão **Só gravar no
descanso** expõe esse passo isolado, para quem já pesou a roupa por fora.

A matemática está em `core/posewarp.py`. Para uma deformação linear,

    v_deformada = ( Σ_j w_j · pose_j · descanso_j⁻¹ ) · v = M · v

e o que se quer é a malha `v'` que, deformada pela pose temporária, dê a peça
já ajustada: `M · v' = v_fit`, ou seja `v' = M⁻¹ · v_fit`. Vértices sem peso
nenhum, ou com uma mistura degenerada, ficam parados e são contados no aviso.

### A blusinha com o peito alto demais

Ponha um **Empty** no bico da taça da roupa, encostado no tecido, escolha ele em
*Busto → Marcador* e deixe *Espelhar* ligado. Ao ajustar, essa área desce até o
peito da personagem. Não precisa pintar nada. Detalhes e números em
[O busto — um marcador, não pintura](#o-busto--um-marcador-não-pintura).

### Preservar folga — leia antes de desligar

A folga de uma peça **é o desenho dela**: a barra solta, a frente aberta, a
manga larga. Por isso a folga original de cada vértice é medida antes do
ajuste e usada como alvo, em vez de uma distância única.

- **Preservar folga ligado** (padrão) — o caimento é mantido. O ajuste
  resolve penetração e acompanha o corpo, sem apertar a peça.
- **Desligado** — todo vértice vai para a folga mínima. Só serve para peças
  coladas à pele: **um casaco vira collant**.
- **Apertar** (0..1) — aperta a peça aos poucos em direção à folga mínima,
  mantendo o controle.

## O algoritmo

O METATAILOR **não é um shrinkwrap simples** — o shrinkwrap é só a primeira
de quatro etapas. Um shrinkwrap puro achataria a espessura da peça,
derreteria as partes rígidas e esticaria triângulos. As etapas:

### 1. Projeção (`core/project.py`)

Raios para **dentro e para fora** da superfície, mais `find_nearest` como
rede de segurança. O alvo não é a pele, e sim a pele **afastada pela folga
daquele vértice**.

> **A folga é por vértice, não global.** Esta foi a lição mais cara do
> projeto: a primeira versão usava um `offset` único para todos os vértices.
> Num teste com esfera funcionava; num casaco real, destruiu a peça — a
> frente aberta colou no peito, as mangas viraram tubos colapsados e os
> bolsos achataram nas coxas. `test_looseness.py` trava esse comportamento.

A ordem de busca também importa: o raio **para dentro** tem prioridade,
porque responde "que parte do corpo está sob este vértice". O ponto mais
próximo entra só como último recurso — perto da axila ele agarraria o tronco
em vez do braço, e a manga desabaria sobre o peito. Acertos com normal
divergente são descartados.

#### Casar pela normal — a axila

Na axila e no vão do pescoço o vértice da roupa fica **entre duas superfícies
de corpo viradas uma para a outra**. A manga fica entre o braço e o tronco; o
vértice pertence ao braço, mas se o tronco estiver mais perto, `find_nearest`
devolve o tronco, e então a correção empurra o vértice *para longe do tronco*,
ou seja, **para dentro do braço**. Quanto mais o solver "corrige", pior fica.

A normal da própria peça é quem sabe a resposta: o corpo que ela veste está do
lado de dentro dela. O raio nessa direção acha o braço. Ele atravessa até 8
faces **rasantes ou de costas** antes de desistir — num vinco o raio raspa
várias antes de achar a que de fato olha para o vértice — e descarta acerto
cuja normal faça menos de `cos = 0,25` com o raio, porque ali a normal não diz
nada confiável sobre de que lado está o corpo.

O ponto mais próximo ainda tem a última palavra quando acusa **penetração de
verdade**: a guia pode estar olhando para um lado enquanto um osso fino já
furou o pano por outro.

Medido em `test_axila.py`, com a manga a 10 mm do tronco e a 20 mm do braço
pedindo 25 mm de folga: pelo ponto mais próximo ela termina a **19,3 mm** do
braço, ou seja, *mais perto* do que começou; com a guia, a **25,0 mm**,
exatamente a folga pedida.

O raio só é lançado para quem está **violando a folga**, porque `find_nearest`
devolve o mínimo global: se o vizinho mais próximo já está confortável,
nenhuma outra superfície do corpo está mais perto, e o vértice ficaria parado
de qualquer jeito. Essa guarda é otimização pura — o resultado sai **bit a bit
igual** — e é ela que torna o raio barato. Medido no mesmo processo, melhor de
3, em 24 mil vértices: **4,70 s** sem raio nenhum, **5,15 s** com raio e
guarda (+10%), **6,53 s** sem a guarda (+39%).

#### Desigualdade de plano em vez de alvo pontual

A correção é **só ao longo da normal, nunca de lado**. O alvo não é o ponto
`superfície + normal × folga`, e sim a desigualdade contra o plano tangente:
`normal · ponto ≥ normal · superfície + folga`. A diferença entre as duas
formas é exatamente a componente tangencial, e descartá-la deixa o vértice
**livre para deslizar** pela pele, levado pela relaxação.

Honestamente: **medir não mostrou ganho nenhum.** No torso redondo do
`test_bust.py` a troca deu resultado idêntico em toda configuração testada —
10,1 contra 10,2 mm de folga, 835 contra 835 vértices de mama furando o pano.
Num corpo convexo o ponto mais próximo já fica quase na direção da normal, e a
componente tangencial é desprezível; ela só aparece onde o corpo é côncavo.
Está aqui por ser a formulação correta de um shrinkwrap, não por um número.

#### Exigir face real — a borda aberta

Antes de empurrar um vértice, o addon confirma com um raio que existe **face do
corpo** na direção da correção.

O motivo é a **borda aberta**. O `find_nearest` devolve o ponto mais próximo da
superfície e a normal do *triângulo* onde ele caiu; quando esse ponto cai no aro
de uma malha aberta, a normal dali não diz nada sobre de que lado o corpo está.
O caso mínimo é um tubo sem tampa: para um vértice 10 cm acima da boca, sobre o
eixo, o ponto mais próximo é o aro e a normal do aro é radial, então
`(vértice − aro) · normal` dá **−300 mm**. O vértice é declarado 30 cm *dentro*
do corpo e a correção o manda 303 mm para o lado. Com a verificação ele se move
**0 mm**.

Corpos abertos não são caso raro: torso cortado na cintura, cabeça sem o corte
do pescoço, uma peça servindo de corpo. E o risco da mudança — um raio a mais
recusando contato bom — está medido: numa esfera fechada o resultado sai **bit
a bit idêntico** (diferença 0,0 m, os mesmos 362 vértices movidos) por 2% a mais
de tempo numa casca de 12 mil vértices. Em malha fechada o raio sempre acerta.

Vale para a projeção **e** para a despenetração, que é a etapa que de fato
teleporta — ela roda por último.

### 2. Rigidez (`core/rigidity.py`)

Vértices pintados no grupo `Drapy_Rigidity` formam **conglomerados** conectados.
Cada conglomerado recebe a melhor transformação **rígida** (rotação +
translação, sem escala) via SVD — o algoritmo de Kabsch. Congelar os vértices
deixaria a peça rígida para trás; deixá-los livres a deformaria. A correção de
reflexão no SVD evita que um grupo quase coplanar vire do avesso.

### 3. Relaxação (`core/relax.py`)

Projeção de restrições estilo *Position Based Dynamics*: comprimento das
arestas (estiramento) e curvatura local (dobra), com os vértices rígidos
ancorados.

> **Cuidado ao mexer aqui.** As correções são acumuladas em forma de Jacobi e
> **precisam** ser divididas pelo número de restrições que tocam cada vértice
> (`inv_count`). Sem isso, um vértice de valência 6 recebe 6× a correção
> necessária e o solver diverge — na prática as coordenadas explodem para
> ~1e27. Isso aconteceu de verdade durante o desenvolvimento.

#### A banda livre de comprimento

Puxar toda aresta de volta ao comprimento exato de repouso, em toda iteração,
faz a mola brigar com a projeção justamente onde o tecido **precisa** esticar:
ao subir por cima de um relevo. A relaxação desfaz parte do que a projeção
acabou de ganhar.

Agora o comprimento é livre dentro de uma **banda** em torno do repouso. Dentro
dela age só uma mola fraca (*Mola na banda*, 0,08); fora dela a correção volta
com **força total**, independente do controle *Estiramento* — e essa distinção
é o recurso inteiro. A primeira versão aplicava a força do usuário também ao
excesso, e aí a banda não limitava nada: o 99º percentil do estiramento *subiu*
de 1,88× para 2,34× em vez de cair, porque dividir ainda pela valência deixa a
correção em ~8% do erro por iteração.

**A banda é assimétrica, e isso é medido.** No fixture do busto, contando pela
medida honesta (`test_bust.py::uncovered`, que olha pelo lado do corpo):

| configuração | mama descoberta | estiramento máx | p99 | aresta mais comprimida |
|---|---|---|---|---|
| mola dura (antes) | 835 / 2065 | 3,43× | 1,88× | 0,32× |
| banda 0,65–1,6 | 694 / 2065 | 3,26× | 2,32× | **0,10×** |
| **banda 0,95–1,6** | **702 / 2065** | 3,25× | **1,74×** | **0,34×** |
| mola solta (`Estiramento` = 0) | 678 / 2065 | 3,87× | 2,60× | — |

Duas conclusões que custaram medição:

- **O teto é 1,6 e não o 1,35 da referência.** Com 1,35 a cobertura não melhora
  **nada** — 836 descobertos contra os 835 da mola dura. Acima de 1,6 ela
  também não melhora mais, e a distorção cresce.
- **O piso é 0,95, quase fechado.** Soltar o piso não compra cobertura (0,65 dá
  694 contra 702) e deixa triângulo colapsar: no fixture do `test_fit.py` uma
  aresta encolheu a **0,10×** o original com piso 0,65, contra 0,34× com 0,95 —
  melhor, aliás, que os 0,32× do addon de ontem. Quem estica precisa de
  liberdade; quem encolhe, não.

**O que a banda não é:** um invariante da malha final. A projeção e a
despenetração rodam *depois* da relaxação, dentro do mesmo ciclo, e reesticam —
daí um máximo de 3,25× com teto nominal de 1,6×. A banda é restrição do solver.
O que ela garante é **relativo**: em toda estatística ela estica menos que
soltar a mola de vez, que é a outra forma de comprar o mesmo afrouxamento.

E o preço está dito: a cobertura custa distorção. O p99 vai de 1,88× para
1,74× aqui — neste caso caiu — mas com piso 0,65 subia para 2,32×. É a
assimetria que paga a conta.

#### Impedir inversão de triângulo

Dividir as correções de Jacobi pela valência mantém o solver estável no
conjunto (é o aviso acima), mas não impede o caso **local** em que a soma das
correções que chegam a um vértice o leva para o outro lado do seu próprio
triângulo. A face vira do avesso, a normal inverte, e a rigidez de dobra passa
a defender a forma errada dali em diante.

Acontece, e está medido no fixture do busto: 310 faces invertem durante os
passos e 43 terminam invertidas; com 20 iterações de relaxação são 1910, e a
menor área de triângulo vai a 1,7e-07.

A guarda verifica cada passo de relaxação e desfaz, por bisseção e só nos
vértices culpados, a parte da correção que inverteu. O resultado é honesto e
desigual:

| configuração | invertidos no fim | menor área |
|---|---|---|
| padrão (4 iter), solto | 43 | 1,81e-06 |
| padrão, limitado | 37 | 1,75e-06 |
| 20 iter de relax, solto | 24 | 1,66e-07 |
| 20 iter de relax, limitado | 18 | **2,20e-06** |

No padrão é quase empate — as inversões que sobram **não nascem na
relaxação**, e sim na projeção e na despenetração, que rodam depois dela. O
ganho mora onde o problema é grande: com muitas iterações a menor área melhora
**13 vezes**. E essa é justamente a configuração recomendada quando a peça não
cobre um relevo, então a guarda protege a alavanca que o próprio README manda
puxar.

Custo medido no mesmo processo, melhor de 3, em 24 mil vértices e 48 mil
triângulos: **+6%** (3,36 s contra 3,55 s). A foto de antes do passo é uma
cópia (N,3) por iteração, e só é tirada quando a guarda está ligada.

**Uma variante foi testada e descartada:** estender a guarda ao fim de cada
ciclo, para pegar também o que a projeção e a despenetração torcem. A área
mínima melhorava (6,1e-06) mas **137 vértices passavam a penetrar o corpo**, de
zero — metade do caminho de volta da despenetração é de volta para dentro. O
`test_dobra.py` trava esse zero.

### 4. Despenetração (`core/depen.py`)

Vértices do lado errado da normal do corpo são empurrados para fora, com
margem configurável. A atenuação por altura reduz a correção nas faixas
inferior e superior da peça (barras, punhos).

As quatro etapas são **alternadas** em ciclos curtos, não executadas uma vez
em sequência — é assim que converge.

### O busto — um marcador, não pintura

O painel *Busto* existe por causa de dois problemas diferentes, e vale separar
os dois porque eles pedem soluções diferentes.

**Problema 1: a correspondência erra onde o corpo é convexo.** O ponto do
corpo mais próximo de um vértice que está sobre a mama costuma ser a **costela
logo abaixo dela**: o vértice assenta ali, a medida diz que está confortável, e
a mama fica do lado de fora do tecido. Pelo mesmo motivo a roupa herda ali os
pesos do **tronco** em vez dos ossos de peito — o seio se mexe e o pano não
acompanha. A saída é parear: os vértices da taça consultam um **BVH só da
região do busto no corpo**, e aí o alvo é o próprio seio.

**Problema 2: a taça está no lugar errado.** Uma blusinha desenhada para outro
corpo tem a taça 10 ou 15 cm acima do peito. E aqui vem o ponto que não é
óbvio: **o pareamento sozinho não conserta isso.** Ele troca o alvo da
consulta, e só. Um vértice de taça 12 cm acima do peito mede folga *positiva*
contra o seio, conclui que está confortável, e fica exatamente onde está.
Medido no fixture do `test_marker.py`: com pareamento, a taça desce **0,0 cm**.

Para o problema 2 é preciso **mover** o tecido, e é isso que o marcador faz.

#### Como se usa

1. Ponha um **Empty** no bico da taça da **roupa**, onde ela está hoje.
   Encoste no tecido — com snap à superfície, se puder.
2. Escolha ele em *Marcador*. Deixe *Espelhar* ligado e o outro lado sai
   sozinho, refletido no **eixo do corpo** (não no `x = 0` da cena, para o
   personagem poder estar fora da origem).
3. *Raio* diz que pedaço da peça o marcador pega — 8 cm por padrão, com queda
   suave (`smoothstep`), para a área puxada encostar no resto sem deixar vinco
   na borda.
4. *Conferir* diz, antes de ajustar, quantos vértices entraram, onde está o
   peito do corpo e de quanto vai ser o puxão.

**Não existe mais pintar o busto.** A pintura era trabalhosa e errava fácil — o
pincel pegava o avesso da peça, a máscara vazava para a barriga. Um `Drapy_Bust`
pintado **no corpo** continua sendo lido, para não quebrar quem já pintou, mas
o painel não oferece o pincel e nada passa a escrever esse grupo. É a mesma
regra dos nomes com prefixo `MT_`: lidos, nunca mais escritos.

#### Onde está o peito do corpo

Em ordem, e sem pré-configuração de personagem:

1. **Ossos de peito do rig** (`breast.*`, `peito`, `seio`, `bust`, `boob`…) —
   o caminho normal, e a informação que quase todo personagem já traz pronta.
   `chest` fica de fora de propósito: em muitos rigs é o osso da caixa
   torácica, e incluí-lo faria a região engolir o tronco inteiro.
2. Um `Drapy_Bust` pintado no corpo, se existir — legado.
3. **Marcador no corpo**, opcional: um Empty no bico do peito, para rig sem
   osso de peito. *Conferir* avisa quando esse é o caso, e o *Ajustar* também.

O **bico** é o vértice da região que mais se afasta do eixo vertical do
personagem — não a média da região, que cairia para dentro da mama e deixaria
o alvo enterrado na pele.

#### O alvo é o bico, rente — não a folga de hoje

Em quase todo o resto do addon a regra é *preservar a folga de cada vértice*, e
aqui ela é justamente o erro. A taça de uma blusinha alta demais está a 15 cm
do corpo porque naquela altura **não há peito nenhum, só ar**. Medir essa
distância e repeti-la no destino joga a taça **18 cm** para baixo quando o
certo são 16. Medido, e foi a primeira versão.

A forma da taça já carrega o volume do peito; o que falta é ela estar no lugar.
Então o bico da taça vai para o bico do peito mais a folga de ajuste — *Folga
mínima* + *Folga no busto*, uns 10 mm. O puxão sai quase só vertical: 16 mm de
lado contra 165 mm de queda, no fixture.

#### Os dois marcadores se sobrepondo

Onde as duas taças se encontram, no meio do peito, vale a **média** dos dois
deslocamentos, nunca a soma — somar moveria o tecido dali pelo dobro da
distância. O divisor nunca cai abaixo de 1, para que um marcador sozinho
aplique a queda suave inteira (`peso × deslocamento`).

#### Na transferência de pesos, a busca sai de outro lugar

A transferência roda **depois** do ajuste, quando a taça já desceu — mas o
Empty não desceu junto, porque é um objeto do usuário e o addon não mexe nos
objetos dele. Procurar a taça onde o marcador está encontraria o ombro. Como
depois do ajuste a taça está, por construção, em cima do bico do peito, é de lá
que a busca sai.

#### O que o marcador resolve e o que não resolve

Medido em `test_marker.py`, numa blusinha com a taça 12 cm acima do peito:

| | taça desce | mamas furando o pano |
|---|---|---|
| início | — | 738 de 1730 |
| pareamento sozinho | **0,0 cm** | 302 |
| marcador | **13,4 cm** | 302 |
| marcador + *Folga* 20 mm + 20 iterações | 13,4 cm | **0** |

Ou seja: o marcador resolve **posição**, e é só isso que ele promete. Cobrir o
bico do peito é outro problema — os descobertos que sobram estão todos no anel
mais saliente da mama, onde o limite é folga e iterações, não para onde o
tecido está mirando. Se o peito ainda atravessar depois do marcador, suba
*Folga* e *Iterações*.

Detalhe que custou um fixture: um triângulo do corpo só entra na sub-malha da
região se os **três** vértices estão nela. Aceitar os que só encostam faria a
sub-malha vazar para o tronco, que é justamente o que se quer evitar.

### Transferência de pesos (`core/weights.py`)

Mais cuidadosa que o Data Transfer do Blender: interpola os pesos por
coordenadas baricêntricas no triângulo mais próximo, estima a **incerteza**
(divergência de normal, distância, discordância com vizinhos) e suaviza
**apenas onde está duvidoso**, preservando definição no resto. Por fim, poda
para N influências por vértice e renormaliza.

## Desempenho

Medido nesta máquina, 6 iterações:

| Vértices | Ajuste | Ajuste sem *Casar pela normal* | Pesos |
|---|---|---|---|
| 7.000 | 1,2 s | 1,1 s | 0,5 s |
| 24.000 | 5,2 s | 4,7 s | 1,9 s |

Escala linear. As consultas de BVH são laço em Python — é aí que está o
tempo.

Custo das três mudanças do Passo 1 e 2, medido **no mesmo processo**, melhor de
3, em 24 mil vértices:

| configuração | tempo | contra a base |
|---|---|---|
| sem nenhuma das três | 3,98 s | — |
| + banda livre de comprimento | 4,00 s | 0% |
| + exigir face real | 3,90 s | 0% (dentro do ruído) |
| + impedir inversão (padrão de hoje) | 4,23 s | **+6%** |

Ou seja: a banda é de graça, a verificação de face custa 2% quando muitos
vértices precisam ser movidos e nada quando não precisam, e os 6% são todos da
guarda de inversão, que recalcula as normais de face a cada passo de
relaxação. Rodadas separadas do `test_perf.py` deram entre 5,7 s e 7,6 s para
o mesmo código — é por isso que o número acima é de um processo só.

> Meça sempre **no mesmo processo e pelo melhor de 3**. Esta máquina varia
> muito: o mesmo código mediu 3,6 s num dia e 5,3 s no outro, e numa execução
> a variante com raio chegou a sair mais rápida que a sem. Comparar entre
> execuções fez uma mudança de 10% parecer 3×. O METATAILOR original usa C# com Burst + GPU, então é ordens de
grandeza mais rápido.

## O que este addon **não** faz

Diferenças honestas em relação ao produto original:

- **Simulação dinâmica de tecido.** Aqui há relaxação quase-estática, não um
  solver com caimento e inércia. Para isso, use o modificador *Cloth* nativo
  do Blender, que é maduro e cobre bem esse caso.
- **Camadas** (várias peças empilhadas, com colisão entre elas).
- **Pose warp sem esqueleto.** O warp implementado usa os pesos e os ossos
  para gravar a malha na pose de descanso; se o corpo não tem rig, não há o
  que inverter. Também não há detecção da pose da roupa: o ângulo dos braços
  é você quem diz.
- **Auto-rig por landmarks** — desnecessário se o corpo já tem esqueleto.
- Marketplace, Tripo (IA), Xsens, plugins.

## Testes

Os testes headless cobrem estabilidade numérica, ausência de penetração,
preservação da forma rígida, estiramento das arestas e correção dos pesos:

```
blender --background --factory-startup --python test_fit.py
blender --background --factory-startup --python test_looseness.py
blender --background --factory-startup --python test_coat.py
blender --background --factory-startup --python test_pose.py
blender --background --factory-startup --python test_warp.py
blender --background --factory-startup --python test_bust.py
blender --background --factory-startup --python test_band.py
blender --background --factory-startup --python test_borda.py
blender --background --factory-startup --python test_dobra.py
blender --background --factory-startup --python test_axila.py
blender --background --factory-startup --python test_marker.py
blender --background --factory-startup --python test_marker_ops.py
blender --background --factory-startup --python test_ops.py
blender --background --factory-startup --python test_install.py
blender --background --python test_ui.py
```

`test_ui.py` roda **sem** `--factory-startup`, com o addon instalado, porque é
assim que o usuário o usa.

Os sete primeiros são regressões de bugs reais:

- `test_looseness.py` — a folga. Garante que uma peça folgada mantenha o
  caimento e que o modo colado continue apertando quando pedido.
- `test_coat.py` — o casaco de frente aberta com mangas separadas e peitos
  penetrando o tecido. Pega o bug em que a medida e a correção usavam
  consultas diferentes e os vértices teleportavam.
- `test_pose.py` — roupa em T-pose sobre corpo em A-pose. Confere que a
  manga herda os pesos do **braço** (100%, contra 96% sem a correção), que a
  pose do esqueleto volta intacta e que sem a pose de descanso algum vértice
  acaba deformado duas vezes (pior vértice 6,7 cm contra 2,1 cm).
- `test_warp.py` — o caso 2: rig com **descanso em A-pose** e roupa em
  T-pose. A manga começa a 36,9 cm do braço caído; depois de vestir, o pior
  vértice fica a 2,1 cm, a malha guardada está em A-pose (ponta em z=0,161
  contra 0,500 da T-pose) e os pesos vão 100% para o osso do braço. Inclui a
  verificação isolada de que `unskin` desfaz `skin` exatamente (erro 4e-16).
- `test_bust.py` — a roupa clipando no peito. Trava o pareamento de regiões:
  o peso que vai para os ossos de peito sobe de 63% para 100%, a folga sobre
  a mama de 10,1 mm para 13,8 mm, e fora da taça os pesos não mudam em nada.
  Trava também a cobertura medida pelo lado do corpo: de 2065 vértices de
  mama, 1795 ficam fora do tecido no início, 835 depois do ajuste solto e 129
  com o pareamento.
- `test_band.py` — a banda livre de comprimento das arestas. Compara três
  configurações no fixture do busto e trava as duas coisas que justificam o
  recurso: a banda cobre mais mama que a mola dura de antes (702 contra 835 de
  2065) e, em pico **e** em p99, distorce menos que soltar a mola de vez, que é
  a outra forma de comprar o mesmo afrouxamento (3,25× e 1,74× contra 3,87× e
  2,60×). Mede o p99 e não só o máximo de propósito: o máximo mora sempre na
  aresta mais curta do fixture, de 2,0 mm, onde 3× são 4 mm de deslocamento.
- `test_borda.py` — a borda aberta na malha do corpo. Um tubo sem tampa, feito
  à mão porque o cilindro do Blender vem com tampas. Trava o teleporte de 303 mm
  virando 0 mm e, no outro sentido, que numa esfera fechada a verificação não
  muda **nada** — diferença 0,0 m, não "pequena".
- `test_dobra.py` — a inversão de triângulo nos passos de relaxação. Trava o
  ganho onde ele existe (menor área 13× melhor com 20 iterações), diz em voz
  alta que no padrão é quase empate, e trava a regressão da variante descartada:
  a penetração tem de continuar em zero.
- `test_marker.py` — a blusinha com a taça alta demais, pela matemática. Com
  pareamento de região a taça desce 0,0 cm; com o marcador, 13,4 cm, parando na
  altura do peito. Mede também que a área puxada é local, que o espelho reflete
  no eixo do corpo e que fora do raio nada se mexe.
- `test_marker_ops.py` — o mesmo pelo caminho do usuário: um Empty na cena e os
  botões do painel. Confere que o Empty é lido em espaço de mundo, que o
  espelho puxa o outro lado, que *Conferir* avisa quando o marcador está no ar,
  que um rig **sem osso de peito** é recusado com explicação e volta a
  funcionar com *Marcador no corpo*, e que sem marcador nada é puxado.
- `test_ui.py` — desenha os painéis em 128 combinações contra um layout dublê.
  Um painel quebrado não aparecia em nenhum outro teste: o addon registrava, os
  operadores rodavam, a suíte ficava verde, e o usuário via um `AttributeError`
  no lugar do painel.
- `test_axila.py` — a manga entre o braço e o tronco. Com a correspondência
  por ponto mais próximo ela termina a 19,3 mm do braço, mais perto do que
  começou; casando pela normal da peça, a 25,0 mm, exatamente a folga pedida.
  O fixture é feito à mão: duas caixas fechadas viradas uma para a outra e um
  retalho de manga na fresta, mais perto do tronco.

Ao escrever um fixture de teste com esqueleto, dois tropeços custaram tempo:
girar o osso no seu **Y local** é uma torção ao longo do próprio braço (a
ponta não desce), e um cilindro do Blender só tem os anéis das pontas — a
interpolação baricêntrica entre eles mistura os pesos ao longo de todo o
membro. O fixture constrói o tubo à mão, com anéis intermediários.

Um terceiro tropeço veio com `test_bust.py`. A primeira versão do fixture
unia duas esferas ao cilindro do torso com `join`, e o resultado era
auto-interseccionante: no colo e na lateral sobravam faces internas, onde
"dentro ou fora" simplesmente não tem resposta — a consulta devolvia ora uma
face, ora outra, e o teste acusava 7 vértices penetrando que eram só o
fixture se confundindo. A mama agora é uma **protuberância** da própria
parede do torso, que é manifold: aí o teste mede o algoritmo, não o fixture.

## Licença

**GPL-3.0-or-later.** O texto completo está em `LICENSE`, na raiz do
repositório. Addons de Blender que usam `bpy` são obras derivadas do Blender,
que é GPL, então essa é a licença natural — e é a que permite reaproveitar
código de outros addons do ecossistema.

### Créditos e referências

- **METATAILOR** (produto comercial de terceiros) — o desenho do pipeline em
  quatro etapas e os nomes dos parâmetros vêm da análise dessa ferramenta.
  Nenhum código foi copiado: o que há aqui foi escrito do zero a partir do
  entendimento do método.
- **cvELD ShellFitBrush**, de Land-Y (GPL-3.0-or-later) — fonte de ideias para
  a evolução do solver. Cinco já foram aproveitadas, **só como ideia, sem
  portar código**:

  1. a restrição contra o plano tangente em vez de alvo pontual
     (`fit_cloth.py::project_contact`);
  2. a correspondência por raio guiado, com rejeição de acerto rasante e
     travessia de backface (`fit.py::contact`);
  3. a banda admissível no comprimento das arestas com mola fraca interna
     (`fit_cloth.py::edge_project`) — os limites aqui são 0,95/1,6 e não os
     0,65/1,35 de lá, por medição, e a formulação de Jacobi com `inv_count` é
     a daqui;
  4. a validação de que o ponto mais próximo está numa face real e não numa
     borda aberta (`fit.py::face_contact`);
  5. o limite de dobra por passo (`fit_cloth.py::fold_constraints`) — lá é
     restrição de diedro entre faces vizinhas, aqui é verificação do passo com
     bisseção, mais simples e sem tabela de pares de faces.

  Continuam na fila: ARAP por SVD, shape matching sobreposto e auto-colisão.
  **Se algum trecho de código for portado daqui, anote-o nesta lista e no
  arquivo em questão** — a GPL exige preservar o aviso de copyright e indicar
  o que foi modificado.
- **Müller et al. (2005)**, *Meshless Deformations Based on Shape Matching*,
  e **Sumner et al. (2007)**, *Embedded Deformation* — a base teórica do
  shape matching e do ARAP citados acima.
