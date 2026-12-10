---
titulo: Para quem executa
ordem: 4
---

# Para quem executa

## O dia a dia

1. Abra o QGIS com a sua imagem e os seus dados, clique em **Carregar as camadas do Feixe** e deixe o modo **Executar**.
2. Confira a atividade no botão de texto da barra, por exemplo "Aquisição BC100 - Hidrografia · 2534-3 · 12/40": a atividade, o lote e quantas cargas suas você já concluiu nele.
3. Clique em **Próxima carga** (Alt+Shift+N). O mapa enquadra a carga, que fica com contorno magenta em **Minhas cargas**.
4. Trabalhe na carga normalmente, com as ferramentas do QGIS.
5. Terminou? **Concluir carga** (Alt+Shift+C) conclui a atual e já leva para a próxima.

As cargas vêm em ordem geográfica, sem saltos: o Feixe varre a folha por linhas, de norte a sul, indo de oeste para leste numa linha e voltando de leste para oeste na seguinte. A próxima é sempre a que vem depois da atual (ou da última que você concluiu) nessa ordem; no fim da folha ele volta às que ficaram para trás. O **Continuar no QGIS** do painel segue a mesma ordem.

Se uma carga precisa esperar (falta insumo, dúvida para o supervisor), **Pular** (Alt+Shift+P) deixa para depois e vai para a próxima; ela volta quando acabarem as outras do lote.

A camada **Minhas cargas** mostra o seu trabalho sem esconder a imagem: a atual só com contorno, as pendentes com uma hachura leve, as concluídas recentes em verde e as mais antigas em cinza. **Meus lotes** mostra a moldura dos lotes em que você tem cargas.

## Mais de uma atividade

Se você tem cargas em mais de uma atividade (por exemplo, a aquisição de hidrografia e a revisão de outro tema), cada uma fica no seu subgrupo em **Feixe › Execução**, com o nome da atividade, e só uma fica ligada: a atividade em que você está. **Próxima carga**, **Pular** e **Concluir** andam só nela, sem saltar para outra.

Para trocar, clique no botão da atividade na barra (ou **Trocar de atividade**, Alt+Shift+A): a lista mostra as suas atividades e o que falta em cada uma. Ligar outro subgrupo na árvore de camadas também troca. Quando as cargas da atividade acabam e você tem trabalho em outra, o Feixe leva você para ela: abre um aviso dizendo qual atividade terminou e para qual você vai, com o que falta nela (por exemplo "Agora você vai para Aquisição BC100 - ADE (12 cargas)"). Ao clicar em **Ir para…**, o subgrupo da atividade nova fica ligado, o da antiga desliga, e o mapa vai até a primeira carga (ou ocorrência, na correção de inspeção). A próxima atividade é a primeira com trabalho na ordem da lista do botão. Quando o trabalho chega pela sincronização numa atividade que ainda não está na árvore (o supervisor passou um lote de outra atividade), o Feixe monta o subgrupo dela sozinho; se você já tinha terminado tudo, o aviso leva você para ela. No modo Avaliar não há aviso: a troca espera você voltar ao modo Executar. Se você terminou tudo, em todas as atividades, não há para onde ir: **Próxima carga**, **Pular**, **Concluir** e o botão da atividade ficam esmaecidos. Nada disso pede reiniciar o QGIS: quando chega carga nova, os botões voltam a ligar sozinhos na sincronização seguinte. Escolher uma carga ou um lote de outra atividade no painel (**Continuar no QGIS**) também passa o QGIS para a atividade dela.

## Concluiu errado?

Clique em **Desfazer conclusão** (Alt+Shift+Z) na barra: a última carga que você concluiu na atividade volta a pendente e vira a carga atual. Para desfazer outra, selecione-a em **Minhas cargas** antes de clicar. Vale até 24 horas depois de concluir e enquanto o supervisor não encerrar a etapa; depois disso, fale com o supervisor.

No painel, em **Execução › Minhas cargas**, a aba **Concluídas** também tem **Desfazer**, com as mesmas regras. E dá para marcar ou desmarcar pela tabela de atributos de Minhas cargas: o Feixe aplica as mesmas regras da barra.

## Quando o lote acaba

O supervisor pode ter deixado uma fila de lotes para você, uma por atividade (a produção e cada tema de controle de qualidade). Quando você conclui a última carga que tinha numa atividade, o próximo lote da fila dessa atividade chega sozinho, mesmo offline, sem esperar o que você tem aberto nas outras. Sem fila, o supervisor recebe o aviso e distribui o próximo.

## Ocorrências para ciência

Quando o controle de qualidade encontra um problema numa carga sua, o Feixe avisa e a ocorrência aparece no grupo **Feedback do CQ**, no topo do grupo Feixe no QGIS, e em **Execução › Para ciência**, no painel. O grupo não depende do modo nem da atividade em que você está: quem já passou para outro tema, está avaliando ou supervisionando recebe do mesmo jeito.

O grupo tem:

- **Ocorrências para ciência**: as que esperam a sua ciência, com o pino laranja e a anotação do avaliador;
- **Com ciência (30 dias)**: as que você já leu, desligada, para consultar;
- **Camadas base**: as camadas em que o avaliador registrou a ocorrência (por exemplo, a posição geográfica de localidade), só com o que há em volta dos lotes, só para leitura. Elas vêm da CCAR: sem conexão, o grupo vem só com as ocorrências.

Veja o ponto, a anotação e a camada base e dê **Ciente** (Alt+Shift+I), uma a uma ou o lote todo. Sem nada selecionado, o primeiro Ciente leva você à próxima ocorrência; o segundo registra. Ciência é retorno para o seu aprendizado: a correção é feita depois, na etapa de correção. O grupo sai do projeto quando não há mais nada para mostrar.

Só pedem ciência as ocorrências das atividades com **ciência de erros**, uma escolha do gerente no Catálogo. Numa atividade sem ela, as ocorrências não chegam a você para Ciente: ficam para a correção de inspeção.

## Correção de inspeção

Se você recebe uma carga de correção, ela é o lote inteiro com todas as ocorrências a tratar:

1. **Próxima ocorrência** (Alt+Shift+J) mostra a próxima por tratar, sem mudar a escala.
2. Corrija no mapa e marque **Tratada** (Alt+Shift+T): o Feixe vai para a seguinte.
3. Na última, a carga se conclui e o lote volta ao supervisor.

## No painel

**Execução** reúne Minhas cargas (pendentes, concluídas, hoje), Minhas amostras, Correção e Para ciência. O **Início** resume o seu andamento e mostra o que pede a sua atenção.
