---
titulo: Para quem supervisiona
ordem: 6
---

# Para quem supervisiona

O trabalho do supervisor acontece quase todo no painel, em **Supervisão**. O QGIS entra para ver no mapa: o modo **Supervisionar** mostra as cargas por responsável, as cargas a atribuir e os lotes, num subgrupo por atividade em produção. Os lotes que estão na fila de alguém já têm destino: as cargas deles aparecem em **Cargas por responsável**, hachuradas na cor da pessoa ("Fulano · na fila" na legenda), e ao identificá-las o formulário diz **Na fila de Fulano**. **Cargas a atribuir** mostra só o que não é de ninguém nem está na fila de ninguém. O painel conta do mesmo jeito: na gaveta do lote e no controle de qualidade, o que está na fila aparece como "na fila de Fulano", e não como a atribuir ou sem avaliador. Uma atividade fica ligada por vez, a que tem mais lotes; ao ligar outra na árvore de camadas, a anterior desliga e as camadas da nova são carregadas da CCAR naquele momento. A camada **Lotes** mostra todos os lotes cujo fluxo passa pela atividade, inclusive os que já passaram por ela e os que ainda vão chegar; clique num deles com **Identificar feições** para ver a etapa atual, o status, o andamento das cargas e o último controle de qualidade.

## Preparar

- **Fluxos.** Em Supervisão › Fluxos, monte o fluxo de cada tema: as etapas, em ordem, cada uma ligada a uma atividade do catálogo. Na etapa de controle de qualidade ficam o padrão do plano (nível de inspeção, limite de qualidade aceitável e fração crítica) e ao menos uma medida a inspecionar: sem medida o controle não teria o que sortear, então o fluxo não se salva assim, e o modelo da CCAR deixa de fora o controle de qualidade de um tema que ainda não tem medida no catálogo. Trocar o limite de qualidade aceitável ou a fração crítica de uma etapa que já tem folhas em controle de qualidade mostra, antes de salvar, o que muda em cada uma (o número de aceitação e o resultado) e deixa escolher entre aplicar a régua nova a elas ou só aos próximos controles. As amostras e as avaliações ficam como estão: só o número de aceitação é recalculado. Se a régua nova não for aplicada na hora, a gaveta de cada folha avisa e oferece **Aplicar**. As folhas com o controle de qualidade já decidido não mudam.
- **Sub-equipes.** Em Supervisão › Equipe › Sub-equipes, dê nome a grupos de pessoas da equipe e ligue cada um às etapas que ele faz, em qualquer fluxo da unidade (por exemplo, "Hidrografia" na aquisição e na revisão de hidrografia, "Avaliadores" no controle de qualidade de todos os temas). Cada etapa tem no máximo uma sub-equipe, escolhida ali ou no editor do fluxo; uma pessoa pode estar em várias. Etapa sem sub-equipe usa a equipe inteira.
- **Catálogo.** Temas, atividades (com o tamanho da célula) e elementos de controle de qualidade são nacionais; o Catálogo mostra o que existe. A ciência de erros (o retorno das ocorrências a quem fez a carga) está desligada nesta versão: as ocorrências seguem direto para a correção de inspeção.

## Criar lotes

Em **Supervisão › Lotes**:

- **Novas folhas**: busque por MI, nome ou nomenclatura, ou escolha no mapa do QGIS (clique numa folha, ou Ctrl e arraste um retângulo para várias).
- **Novo lote livre**: selecione no QGIS os polígonos (bacias, municípios, uma área desenhada) na camada ativa e use a seleção. Com várias feições, cada uma vira um lote, com o nome tirado de um campo da camada; ou junte todas num lote só.

Ao criar, escolha o fluxo. O Feixe abre a primeira etapa e gera as cargas pela grade.

Um lote criado por engano pode ser excluído enquanto não tem trabalho feito (pela gaveta do lote ou marcando vários na lista).

## Distribuir

**Distribuir** (na gaveta do lote, ou marcando vários lotes na lista) entrega as cargas a uma pessoa e, se quiser, monta a **fila** dela: os lotes seguintes chegam sozinhos quando ela termina o atual. A fila de cada pessoa é separada por atividade: uma para cada tema de controle de qualidade (CQ · Hidrografia, CQ · Localidades…) e uma para a produção. Cada uma tem a sua ordem e anda sozinha: quem termina as amostras de CQ de um tema recebe o próximo lote da fila desse tema, mesmo com cargas da produção ainda abertas, e vice-versa. **Equipe** mostra quem está com o quê e permite repassar o trabalho de alguém (férias, troca de equipe).

**Supervisão › Filas** mostra as filas de todos:

- **Precisa de você**, no topo: quem está sem carga e sem fila (quem foi tirado da equipe não aparece), com **+ fila** para cada pessoa, e os lotes que estão na fila sem nada a atribuir (alguém já pegou as cargas), com o ✕ para tirá-los.
- **Por pessoa**: um cartão para cada pessoa com carga ou com fila, com uma caixa para cada atividade dela. O lote que ela tem agora é o 1; a fila vem depois (2, 3…). Cada caixa mostra os cinco primeiros e recolhe o resto em **Mais N lotes**. No controle de qualidade, cada folha traz as amostras por elemento (Omissão 48 · Comissão 6) e a caixa conta amostras; na produção, cargas. Uma atividade sem fila termina numa caixa tracejada **Fila vazia**: clicar nela escolhe lotes para aquela atividade.
- O **⋯** de cada lote da fila leva ao topo, sobe, desce, leva ao fim ou tira da fila; o do lote atual abre o lote ou põe lotes depois dele.
- **+ Pôr na fila** abre a escolha de lotes da pessoa: abas por atividade (só as que ela pode fazer), busca, e os lotes marcados entram no fim da fila na ordem em que você os marcar. Para quem está sem carga naquela atividade, o primeiro marcado é entregue na hora.
- **Por atividade** mostra as mesmas filas agrupadas por atividade, com quem está livre para recebê-las. **Atribuídas pela fila · 7 dias**, ao lado, lista o que a fila entregou sozinha.

A equipe vem do SGBC: quem tem conta ativa, lotação na sua unidade e perfil de execução no projeto. Em **Equipe**, cada linha mostra o primeiro e o último nome da pessoa e, embaixo, a conta do SGBC, para separar nomes parecidos; passar o mouse sobre o nome mostra o nome completo. Para quem está sem carga, **Pôr na fila…** abre o **Pôr na fila** dessa pessoa em **Filas**, na primeira atividade com lotes disponíveis (para quem só avalia, no primeiro tema de controle de qualidade); o primeiro lote marcado é entregue na hora. Quem tem perfil mas não trabalha com você (outra área, fora da ativa) sai das escolhas pelo botão **Tirar da equipe**, na linha da pessoa em **Equipe**. Ela deixa de aparecer ao distribuir, nas filas e ao passar pendentes, e os lotes que esperavam na fila dela saem da fila. Na confirmação, você escolhe o que fazer com as cargas pendentes dela: ficam com ela, voltam a ficar a atribuir ou passam para outra pessoa. A pessoa continua usando o Feixe com o perfil do SGBC, pode concluir o que já tem, e o que fez fica no histórico. **Mostrar quem está fora da equipe**, embaixo da tabela, lista essas pessoas, com **Trazer de volta**. Quem está fora continua nas sub-equipes, riscado, e volta junto.

A coluna **Modo Offline** da **Equipe** libera, pessoa por pessoa, quem pode usar o [Modo Offline](modo-offline.html): salvar as folhas da fila numa pasta para editar o mapa em outro computador ou sem a rede do IBGE. Começa desligada para todos; ligue só para quem precisa. Tirar a permissão não atrapalha quem já está com uma pasta: essa pessoa continua podendo enviar as edições.

Numa etapa com sub-equipe, a sugestão do **Distribuir** sai dela: um lote para cada pessoa da sub-equipe e, se houver mais lotes do que pessoas, de novo entre elas, sem sair da sub-equipe. Na revisão, quem fez a passagem anterior do lote só é sugerido se ninguém mais puder. Na lista de quem recebe, a sub-equipe vem primeiro e as outras pessoas da unidade depois; escolher alguém de fora, ali ou nas filas, só gera um aviso. No alto do **Distribuir** (e do diálogo de amostras do controle de qualidade), **Sugerir entre** troca de onde a sugestão sai, para todos os lotes da seleção: a sub-equipe de cada etapa (o padrão), toda a equipe ou uma sub-equipe escolhida; no controle de qualidade, a sub-equipe escolhida já vem marcada, em partes iguais. No controle de qualidade, sem uma divisão anterior a lembrar, o Feixe propõe dividir as amostras em partes iguais entre os avaliadores da sub-equipe.

Para tirar alguém de uma sub-equipe e redistribuir o trabalho dela entre quem fica, desmarque a pessoa no **Editar** da sub-equipe e salve. Se ela ainda tem lotes nas etapas da sub-equipe, o **Distribuir** abre na hora com esses lotes e com **Sugerir entre** na própria sub-equipe: cada lote já vem sugerido para alguém dela, e as cargas pendentes saem de quem saiu (as concluídas continuam dela). Confira e clique em **Distribuir**. Com uma sub-equipe escolhida em **Sugerir entre**, vale o mesmo em qualquer distribuição: o lote que está só com quem não é dela vem sugerido para alguém dela; no padrão (a sub-equipe de cada etapa), lote que já está com alguém continua com a pessoa.

## Acompanhar e decidir

**Esperando você** junta tudo o que espera uma decisão sua: lotes que terminaram uma etapa, controles de qualidade avaliados, amostras sem avaliador. Para cada grupo:

- **Abrir a próxima etapa**: o lote anda no fluxo, com as cargas geradas, e já pode ser distribuído.
- No controle de qualidade, as folhas vêm agrupadas pelo resultado. Cada linha mostra, por elemento, os não conformes contra o número de aceitação do plano ("2 de 20 · até 2") e o veredito em palavras ("Passou do aceito em Omissão (3)", "No limite em Comissão", "Sem não conformes"). O elemento que passou do aceito fica em vermelho; o que está no limite, onde um não conforme a mais reprovaria, em âmbar. As que mais passaram do aceito vêm primeiro, e entre as aprovadas, as que estão no limite. **Ver detalhe** mostra, por elemento, a conta ("2 não conformes em 20 > Ac 1, reprova a partir de 2"), a régua do plano (população N, nível, letra-código, tamanho da amostra e limite de qualidade aceitável) e o nível de conformidade contra a fração crítica, no velocímetro. **Aprovar** abre a etapa seguinte; **Nova revisão** abre a próxima revisão com outra pessoa e, se quiser, com as correções a fazer à vista.
- **Encerrar**, quando o lote chegou ao fim do fluxo.
- **Encerrar sem as próximas**, quando as etapas que faltam não fazem falta naqueles lotes (por exemplo, uma revisão pontual de algo que eles não têm). A confirmação mostra as etapas que ficam puladas e pede o motivo, que vai para o histórico. Abrir outra etapa depois, pela gaveta, reabre o lote.

Decidir em muitos lotes de uma vez pode levar alguns minutos: cada lote é gravado no banco e, no fim, as cargas da etapa nova saem pela grade. Enquanto isso, a tela mostra o que está sendo feito e, quando dá, quantos lotes já foram; a janela da decisão não fecha até terminar, e a distribuição abre em seguida. Os lotes decididos saem de Esperando você; se você fechar a distribuição sem distribuir, as cargas ficam sem responsável e aparecem no Início, em Precisa de você, e na tela Folhas, de onde se distribui depois.

A observação é opcional (menos ao encerrar antes do fim do fluxo), e toda decisão fica no histórico do lote. A **gaveta** de cada lote (clique no lote) mostra as etapas, as cargas, as amostras, as ocorrências e o histórico, e permite iniciar, concluir, pular ou reabrir uma etapa.

## Controle de qualidade

Ao abrir uma etapa de controle de qualidade, o Feixe cria os planos com o padrão do fluxo e sorteia as amostras, sem repetir células sorteadas em passagens anteriores. Dá para trocar os parâmetros enquanto nada foi avaliado. Num elemento de grade filtrada, se o lote não tem nenhuma feição da camada, ou se o Feixe não consegue ler a camada na base cartográfica, o plano não sai e o aviso diz o motivo; os outros elementos saem normalmente.

Para distribuir as amostras, escolha os avaliadores e o peso de cada um (em porcentagem ou em número de amostras). Podem avaliar as pessoas com perfil de avaliador (V) ou de supervisor (S) no projeto, inclusive você; se ninguém do projeto tiver o perfil V, a lista traz a equipe toda. O Feixe lembra a equipe do último controle de qualidade e oferece reutilizá-la. As amostras de todos os lotes escolhidos são somadas e repartidas, cada pessoa com uma fatia de cada elemento, e quem fez a aquisição de um lote fica de fora das amostras desse lote.

A aba **CQ** mostra o controle de qualidade de um fluxo inteiro, folha por folha, inclusive depois da decisão: Esperando você mostra só o que espera decisão, e a gaveta só o controle de qualidade da etapa atual. Escolha o fluxo nas fichas do topo. A barra diz onde cada folha está em relação ao controle de qualidade: esperando você, em avaliação, em nova revisão, aprovada ou antes do controle de qualidade. **Por elemento** soma, no fluxo, a passagem de controle de qualidade mais recente de cada folha: amostras avaliadas, não conformes, nível de conformidade contra a fração crítica e quantas folhas passaram do aceito. Na lista, cada folha mostra as suas passagens ("1º CQ · nova revisão", "2º CQ · 24 de 66"), os não conformes por elemento na última passagem, a decisão e a etapa em que a folha está agora. **Ver detalhe** abre o resultado de cada passagem, da mais nova para a mais antiga. Filtre pelo estado ou busque a folha; a folha avaliada que espera decisão leva a Esperando você, onde se decide.

## Conflitos

Quando duas pessoas mudam a mesma coisa, uma delas offline, vale a última ação, e nada se perde sem registro. **Supervisão › Conflitos** mostra cada caso, com os dois valores, quem e quando.
