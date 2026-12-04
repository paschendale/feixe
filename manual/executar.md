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

Para trocar, clique no botão da atividade na barra (ou **Trocar de atividade**, Alt+Shift+A): a lista mostra as suas atividades e o que falta em cada uma. Ligar outro subgrupo na árvore de camadas também troca. Quando as cargas da atividade acabam, o Feixe avisa e diz em quais atividades você ainda tem trabalho; a troca é sempre sua, conforme o combinado com o supervisor. Escolher uma carga ou um lote de outra atividade no painel (**Continuar no QGIS**) também passa o QGIS para a atividade dela.

## Concluiu errado?

Clique em **Desfazer conclusão** (Alt+Shift+Z) na barra: a última carga que você concluiu na atividade volta a pendente e vira a carga atual. Para desfazer outra, selecione-a em **Minhas cargas** antes de clicar. Vale até 24 horas depois de concluir e enquanto o supervisor não encerrar a etapa; depois disso, fale com o supervisor.

No painel, em **Execução › Minhas cargas**, a aba **Concluídas** também tem **Desfazer**, com as mesmas regras. E dá para marcar ou desmarcar pela tabela de atributos de Minhas cargas: o Feixe aplica as mesmas regras da barra.

## Quando o lote acaba

O supervisor pode ter deixado uma fila de lotes para você. Quando a última carga de um lote é concluída, a próxima da fila chega sozinha, mesmo offline. Sem fila, o supervisor recebe o aviso e distribui o próximo.

## Ocorrências para ciência

Quando o controle de qualidade encontra um problema numa carga sua, a ocorrência aparece em **Ocorrências para ciência**, no QGIS, e em **Execução › Para ciência**, no painel. Veja o ponto e a anotação e dê **Ciente** (Alt+Shift+I), uma a uma ou o lote todo. Ciência é retorno para o seu aprendizado: a correção é feita depois, na etapa de correção.

## Correção de inspeção

Se você recebe uma carga de correção, ela é o lote inteiro com todas as ocorrências a tratar:

1. **Próxima ocorrência** (Alt+Shift+J) mostra a próxima por tratar, sem mudar a escala.
2. Corrija no mapa e marque **Tratada** (Alt+Shift+T): o Feixe vai para a seguinte.
3. Na última, a carga se conclui e o lote volta ao supervisor.

## No painel

**Execução** reúne Minhas cargas (pendentes, concluídas, hoje), Minhas amostras, Correção e Para ciência. O **Início** resume o seu andamento e mostra o que pede a sua atenção.
