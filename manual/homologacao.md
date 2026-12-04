---
titulo: Instalar a versão de testes
ordem: 2
---

# Instalar a versão de testes (homologação)

Este guia é para quem executa as cargas de trabalho e vai começar a usar o Feixe na versão de testes, a de homologação. Siga os passos na ordem, sem pular nenhum. Leva uns 10 minutos e só precisa ser feito uma vez.

**Você vai precisar de:**

- o QGIS que você já usa no dia a dia (3.22 ou mais novo);
- o projeto do QGIS que você abre normalmente para trabalhar;
- o seu usuário e a sua senha do banco de dados (os mesmos de sempre);
- estar na rede do trabalho.

**O que muda para você:** as suas cargas de trabalho agora vêm do Feixe. O supervisor já distribuiu tudo: quando você terminar a instalação, as suas cargas já estarão lá, separadas por atividade. A camada antiga de cargas sai do projeto.

## Passo 1. Abra o QGIS no projeto de sempre

Abra o QGIS do jeito que você faz todo dia, no mesmo projeto em que você trabalha, com a imagem e as suas camadas.

## Passo 2. Remova a camada antiga de cargas

A camada **vw_carga_trabalho** era o controle antigo das cargas. Ela não vale mais: a partir de agora quem mostra as suas cargas é o Feixe. Por isso ela sai do projeto.

1. No painel **Camadas** (normalmente à esquerda da tela), procure a camada **vw_carga_trabalho**.
2. Clique nela com o **botão direito** do mouse.
3. Clique em **Remover camada…** e confirme com **OK**.

Se você não encontrar a camada, tudo bem: siga para o próximo passo.

## Passo 3. Cadastre o endereço do Feixe de testes

O QGIS precisa saber onde buscar o Feixe. Você faz isso uma vez só.

1. No menu do alto, clique em **Complementos** e depois em **Gerenciar e instalar complementos…**. Abre uma janela.
2. Na coluna da esquerda dessa janela, clique em **Configurações** (último item).
3. Marque a caixa **Mostrar também complementos experimentais**. Sem ela, a versão de testes não aparece.
4. Mais abaixo, em **Repositórios de complementos**, clique no botão **Adicionar…**.
5. Preencha:

    - **Nome:** `Feixe - Homologação`
    - **URL:** `https://paschendale.github.io/feixe/plugins-hml.xml`

    Dica: selecione o endereço acima com o mouse, copie (Ctrl+C) e cole no campo (Ctrl+V). Um caractere errado e não funciona.

6. Clique em **OK**.
7. Clique em **Recarregar todos os repositórios** e espere alguns segundos.

## Passo 4. Instale o Feixe

1. Ainda na mesma janela, na coluna da esquerda, clique em **Todos**.
2. No campo de busca, no alto, digite **Feixe**.
3. Clique em **Feixe - Homologação** na lista.
4. Clique no botão de instalar, embaixo à direita, e espere terminar. Nas versões mais novas do QGIS há dois botões: use **Instalar Complemento Experimental** (o **Instalar Complemento** fica apagado, porque a versão de testes é experimental). Nas mais antigas há um só, **Instalar complemento**.
5. Clique em **Fechar**.

Nas versões mais novas do QGIS, o quadro do Feixe mostra a **Versão disponível (estável)** em branco e o número da versão só em **Versão disponível (experimental)**. É normal: a versão de testes só existe como experimental.

Se o Feixe não aparecer na lista, ou se a instalação der erro (por exemplo, a rede do trabalho bloqueia o endereço), instale pelo arquivo, como no passo seguinte.

## Passo 4 (alternativo). Instale o Feixe pelo arquivo ZIP

Faça este passo só se o Passo 4 não funcionou.

1. No navegador, abra a [página de versões do Feixe](https://github.com/paschendale/feixe/releases).
2. Procure a versão de testes mais recente, a primeira da página com **rc** no nome (por exemplo, `v0.1.0-rc.10`).
3. Em **Assets**, clique no arquivo **feixe-<versão>.zip** (por exemplo, `feixe-0.1.0-rc.10.zip`) e salve no computador. Não abra nem descompacte o arquivo.
4. No QGIS, clique em **Complementos** e depois em **Gerenciar e instalar complementos…**.
5. Na coluna da esquerda, clique em **Instalar a partir do ZIP**.
6. Em **Arquivo ZIP**, clique no botão **…** e escolha o arquivo que você baixou.
7. Clique em **Instalar Complemento**. Se o QGIS mostrar um **Aviso de segurança**, clique em **Sim**.
8. Espere a mensagem de que o complemento foi instalado e clique em **Fechar**.

Instalado assim, o Feixe avisa e se atualiza do mesmo jeito quando sai uma versão nova.

Pronto: aparece uma nova barra de botões no QGIS, a **barra do Feixe**. Se você não a vê, clique com o botão direito numa área vazia das barras do alto e marque **Feixe**.

## Passo 5. Entre com o seu usuário e senha

1. Na barra do Feixe, clique no primeiro botão, **Conectar ao Feixe** (ele tem um ponto cinza).
2. Digite o seu **usuário** e a sua **senha** do banco de dados, os mesmos de sempre.
3. Clique em **Testar e salvar**. O Feixe confere se a senha está certa antes de guardar. Se der errado, ele diz o motivo: confira o usuário e a senha e tente de novo.
4. Na primeira vez, o QGIS pede para criar uma **senha mestra**. Ela protege as senhas guardadas no QGIS. Crie uma que você vá lembrar e **anote em lugar seguro**: o QGIS vai pedir essa senha mestra uma vez sempre que for aberto.

Quando der certo, o ponto do botão fica **verde**.

## Passo 6. Carregue as camadas do Feixe

1. Na barra do Feixe, clique em **Carregar as camadas do Feixe**.
2. Espere alguns segundos. No painel **Camadas** aparece um grupo novo chamado **Feixe**. Dentro dele, em **Execução**, ficam as suas cargas, separadas por atividade:

    - **Minhas cargas**: as células que são suas para fazer;
    - **Meus lotes**: a moldura das folhas em que você tem cargas.

As suas cargas já estão lá, distribuídas pelo supervisor. Você não precisa pegar nem escolher nenhuma.

## Passo 7. Salve o projeto

No menu **Projeto**, clique em **Salvar** (ou aperte **Ctrl+S**). Assim, da próxima vez que você abrir o projeto, o grupo Feixe já vai estar lá e a camada antiga não volta.

## Pronto! Como trabalhar a partir de agora

1. Confira a atividade no botão de texto da barra do Feixe, por exemplo "Aquisição BC100 - Hidrografia · 2534-3 · 12/40": a atividade, a folha e quantas cargas você já concluiu nela. Se você tem mais de uma atividade, clique nesse botão para trocar.
2. Clique em **Próxima carga** (atalho **Alt+Shift+N**). O mapa vai até a carga, que fica com contorno rosa.
3. Faça o trabalho na carga normalmente, como você já faz.
4. Terminou a carga? Clique em **Concluir carga** (atalho **Alt+Shift+C**). O Feixe marca como concluída e já leva você para a próxima.
5. Uma carga precisa esperar (falta algo, tem uma dúvida para o supervisor)? Clique em **Pular carga** (atalho **Alt+Shift+P**). Ela volta depois.

Não precisa salvar nada no Feixe: cada conclusão é guardada na hora. Se a rede cair, continue trabalhando: o Feixe guarda no computador e envia sozinho quando a rede voltar.

Para saber mais, veja o guia [Para quem executa](executar.html).

## Se algo der errado

| O que aconteceu | O que fazer |
|---|---|
| O Feixe não aparece na lista do Passo 4 | Volte ao Passo 3: confira se a caixa **Mostrar também complementos experimentais** está marcada e se o endereço foi colado sem erro. Depois clique em **Recarregar todos os repositórios**. Se ainda assim não aparecer, instale pelo arquivo ZIP (Passo 4 alternativo). |
| O Feixe aparece sem versão, ou o botão **Instalar Complemento** está apagado | É a versão de testes, que é experimental: clique em **Instalar Complemento Experimental**. Se não houver esse botão, confira a caixa **Mostrar também complementos experimentais** (Passo 3). |
| Não aparece a barra do Feixe | Clique com o botão direito numa área vazia das barras do alto do QGIS e marque **Feixe**. |
| "Não conectou" no Passo 5 | Confira usuário e senha. Fora da rede do trabalho o banco não responde: conecte-se à rede e tente de novo. |
| O ponto do botão Conectar está laranja | O Feixe está sem conexão com o banco. Você pode continuar trabalhando; ele envia tudo quando a conexão voltar. |
| O QGIS pede a senha mestra toda vez que abre | É normal: uma vez a cada vez que o QGIS é aberto. |
| O grupo Feixe aparece vazio ou sem as minhas cargas | Avise o supervisor: pode ser que ainda não haja cargas distribuídas para você. |
| Apareceu um aviso de versão nova | Clique em **Atualizar o Feixe** (seta laranja) na barra. Ele se atualiza sozinho em alguns segundos, sem perder nada. |

Em qualquer outra dúvida, chame o seu supervisor.
