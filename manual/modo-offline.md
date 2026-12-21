---
titulo: Modo Offline
ordem: 8
---

# Modo Offline

O **Modo Offline** salva as folhas da sua fila numa pasta, que pode ser um pendrive, para você editar o mapa em outro computador ou sem a rede do IBGE. Quando voltar, **Enviar edições** manda para a base tudo o que você fez.

O botão **Modo Offline** (<img src="icones/offline.svg" alt="" width="20">) aparece na barra do Feixe para quem o supervisor liberou. Se você não vê o botão, peça ao supervisor.

Não confunda com a falta de rede no dia a dia: as suas cargas funcionam sem rede sozinhas, sem clicar em nada (veja [Sem rede e sincronização](offline.html)). O **Modo Offline** serve para editar as camadas do mapa fora da rede do IBGE, o que sem ele não dá.

A página tem cinco partes: entrar no Modo Offline, trabalhar no outro computador, enviar as edições, cópia velha da pasta e o que fazer se algo der errado. Pode imprimir e deixar ao lado do computador.

## 1. Entrar no Modo Offline

Faça isto no computador do IBGE, com o projeto aberto no QGIS.

1. Salve as suas edições no QGIS. Se esquecer, o Feixe avisa: clique em **Salvar e continuar**.
2. Na barra do Feixe, clique em **Modo Offline** (<img src="icones/offline.svg" alt="" width="20">, ou Alt+Shift+B).
3. Abre a janela **Feixe — Modo Offline**. No alto estão as atividades e as folhas que vão, por exemplo *Hidrografia – 2530-1, Hidrografia – 2530-2*: as da sua fila na atividade atual. No modo **Avaliar**, vão as folhas das suas amostras.
4. Em **Selecione um local para salvar o projeto offline**, escolha o lugar. Para usar um pendrive, coloque o pendrive no computador, clique em **Escolher…** e escolha o pendrive.
5. Embaixo aparece o nome da pasta que vai ser criada nesse lugar, por exemplo *Hidrografia - Offline - 2026-12-15*. É essa pasta que você vai levar.
6. Clique em **Converter**.
7. Espere a janela de progresso terminar. Aparece a mensagem **Pronto.** na barra de mensagens do QGIS.

O Feixe sempre cria uma pasta nova dentro do lugar escolhido, com o nome da atividade e a data: *‹Atividade› - Offline - ‹data›*. Com mais de uma atividade, o nome do projeto fica no lugar da atividade. Se já existe uma pasta com esse nome, a nova ganha *(2)*, *(3)*… no fim. Dentro dela vão a cópia do projeto, os arquivos que ele usa, as feições das suas folhas (com 4 km em volta) e as suas cargas. O projeto original fica como estava.

Na barra do Feixe aparece a etiqueta laranja do Modo Offline, com as folhas, as edições que você já fez e as cargas que concluiu desde que entrou, por exemplo *Modo Offline · 1 folha · 23 edições · 2 cargas concluídas*. O projeto aberto agora é a cópia que está na pasta.

Bom saber:

- Clique em **Detalhes** para ver as camadas que vão, quantas feições cada uma tem e o que fica de fora.
- Outras pessoas podem continuar editando estas folhas. Se alguém mexer na mesma feição que você, o Feixe pergunta na hora de enviar.
- Imagens e mapas da internet (serviços online) continuam precisando de internet. Em **Detalhes**, a janela mostra o que não vai na pasta.
- Se o lugar escolhido não serve (pasta de rede, falta de espaço, pendrive que não aceita arquivos grandes, caminho longo demais), o Feixe diz o que fazer antes de criar a pasta. Na dúvida, use a raiz do pendrive.

## 2. Trabalhar no outro computador

1. No QGIS, feche o projeto (menu **Projeto › Fechar**).
2. Se a pasta não está no pendrive, copie a **pasta inteira** para o pendrive. Nunca só o arquivo do projeto.
3. No outro computador, abra o QGIS com o Feixe instalado.
4. Abra o projeto (o arquivo **.qgz**) que está **dentro da pasta**: menu **Projeto › Abrir…**, ou dois cliques no arquivo.
5. Trabalhe normalmente: a barra, a fila, as cargas, o painel e as camadas funcionam como no IBGE. Cada carga que você concluir aparece na etiqueta laranja.

Não precisa de senha nem de rede para trabalhar. Se o outro computador tem outro usuário do Feixe, ou nenhum, tudo bem: a pasta usa o usuário de quem entrou no Modo Offline, e o Feixe mostra *Pasta do Modo Offline do usuário ‹usuário›*. O usuário do outro computador não muda.

Para trocar de computador outra vez, feche o projeto e leve a pasta inteira de novo. Trabalhe sempre na mesma pasta: se você fizer cópias, edite só uma delas.

Se quiser só trabalhar sem a rede do IBGE no mesmo computador, não precisa copiar nada: continue no projeto aberto.

## 3. Enviar as edições

Faça isto num computador na rede do IBGE: o seu ou qualquer outro com o Feixe.

1. Abra o projeto (o arquivo **.qgz**) de **dentro da pasta**.
2. Salve as suas edições no QGIS.
3. Na barra do Feixe, clique no botão verde **Enviar edições** (<img src="icones/devolver.svg" alt="" width="20">, ou Alt+Shift+D). Ele aparece quando há rede do IBGE.
4. Se o Feixe pedir a senha, digite a senha do usuário dono da pasta e clique em **Entrar**. A senha não fica salva no computador.
5. Abre a janela **Feixe — Enviar edições**. Ela diz o que vai acontecer (as edições vão para a base, o projeto original abre e esta pasta é excluída), mostra as edições de cada camada e quantas cargas você concluiu.
6. Clique no botão verde até acabar. Ele mostra o próximo passo:
    - **Escolher ‹n› versões**: alguma feição sua também mudou na base depois que você entrou no Modo Offline. Veja o item 3.1.
    - **Resolver ‹n› edições**: alguma edição não é aceita. Veja o item 3.2.
    - **Sim, enviar ‹n› edições**: está tudo pronto. Clique e espere.
7. No fim, a janela **Envio concluído** mostra o que foi enviado. Clique no botão dela.

Para ver no mapa o que vai, clique em **Ver no mapa**. Para desistir por enquanto, clique em **Ainda não**: nada é enviado e a pasta continua como está.

Se você não editou nada, o botão verde é **Sim, encerrar**: a pasta fecha sem enviar nada.

Depois do envio, o Feixe:

- abre o projeto original, se ele está neste computador; se não está, abre um projeto em branco;
- troca o nome da pasta de *‹Atividade› - Offline - ‹data›* para *‹Atividade› - Sincronizado - ‹data do envio›*;
- manda a pasta para a Lixeira. Se não der (um pendrive sem Lixeira, por exemplo), a pasta fica onde está, com o nome novo, e pode ser apagada. Se você mudou na pasta algum arquivo que não é do Feixe, ela também fica, e o Feixe diz quais arquivos foram.

### 3.1 Escolher versão

Aparece quando uma feição que você editou também mudou na base depois que você entrou no Modo Offline. Pode ter sido outra pessoa, ou você mesmo em outro computador.

1. Clique em **Escolher versão**.
2. A janela mostra a pergunta e as duas versões lado a lado.
3. Clique na versão que deve ficar: **Minha versão** ou **Versão da base**. Para ver a feição no lugar, clique em **Ver no mapa**.
4. Clique em **Próxima** até a última feição, e em **Concluir** nela.

### 3.2 Resolver uma edição não aceita

A base tem regras próprias. Quando uma edição sua quebra uma delas, ela não é aceita, e o Feixe mostra o motivo.

1. Clique em **Resolver**.
2. Para cada edição, escolha uma saída:
    - **Corrigir no mapa**: o Feixe mostra a feição no mapa, selecionada. Corrija, salve e clique em **Enviar edições** de novo.
    - **Descartar esta edição**: essa edição não vai; as outras vão.
3. Clique em **Voltar ao envio**.

## 4. Cópia velha da pasta

Cada pasta é enviada uma vez só. Se você guardou uma cópia da pasta e abre essa cópia depois que o trabalho já foi enviado, o Feixe avisa: *Esta é uma cópia velha: o trabalho já foi enviado.* Nada dessa cópia é enviado.

Se você editou alguma coisa nessa cópia velha, fale com o supervisor.

## 5. Se algo der errado

**Nada foi perdido.** Enquanto o envio não termina, as suas edições continuam na pasta.

- **Senha incorreta.** A janela da senha abre de novo. Digite outra vez.
- **Sem rede do IBGE. Nada foi enviado.** Conecte-se à rede do IBGE e clique em **Enviar edições** de novo.
- **A rede caiu no meio do envio.** Clique em **Enviar edições** de novo. O Feixe continua de onde parou e não envia nada duas vezes.
- **A janela fechou e você não sabe como voltar.** Clique em **Enviar edições** na barra do Feixe.
- **Não deu certo.** Clique em **Detalhes** para ver o motivo. Se não entender, use **Exportar diagnóstico** (menu **Complementos › Feixe**) e mande o arquivo ao suporte, junto com o que você estava fazendo.
- **O Feixe diz que falta parte da pasta.** Copie a pasta inteira de novo, do computador onde ela foi criada, e abra o projeto de dentro dela.
- **Seu supervisor ainda não liberou o Modo Offline para você.** Peça a ele para liberar na tela Equipe.

No projeto original, enquanto houver uma pasta do Modo Offline não enviada, o Feixe lembra disso ao abrir. Clique em **Abrir a pasta do Modo Offline** para ir até ela.

## Para o supervisor

Em **Supervisão › Equipe**, a coluna **Modo Offline** libera ou tira, pessoa por pessoa, quem pode usar o Modo Offline. Começa desligada para todos. Tirar a permissão não atrapalha quem já está com uma pasta: essa pessoa continua podendo enviar as edições.
