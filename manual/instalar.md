---
titulo: Instalação e primeiro acesso
ordem: 2
---

# Instalação e primeiro acesso

O Feixe é instalado pela **versão de testes** (homologação). Siga os passos na ordem, sem pular nenhum. Leva uns 10 minutos e só precisa ser feito uma vez; depois o Feixe se atualiza sozinho.

**Você vai precisar de:**

- o QGIS que você já usa no dia a dia (3.22 ou mais novo);
- o projeto do QGIS que você abre normalmente para trabalhar;
- o seu usuário e a sua senha do banco de dados (os mesmos de sempre);
- estar na rede do trabalho.

As imagens são do QGIS 3.40 em português. Algumas telas do QGIS não estão traduzidas e aparecem em inglês; os nomes abaixo estão escritos exatamente como aparecem. Em outras versões do QGIS, um ou outro nome pode mudar um pouco (por exemplo, **Opções** aparece como **Configurações** em algumas).

## Passo 1. Abra o QGIS no projeto de sempre

Abra o QGIS do jeito que você faz todo dia, no mesmo projeto em que você trabalha, com a imagem e as suas camadas.

## Passo 2. Remova a camada antiga de cargas

A camada **vw_carga_trabalho** era o controle antigo das cargas. A partir de agora quem mostra as suas cargas é o Feixe, por isso ela sai do projeto.

1. No painel **Camadas** (à esquerda), clique com o **botão direito** do mouse em **vw_carga_trabalho**.
2. No menu que abre, clique em **Remover Camada...** e confirme com **OK**.

![Painel Camadas com a camada vw_carga_trabalho marcada](img/instalar/passo2a-camada.png) ![Menu do botão direito com Remover Camada... marcado](img/instalar/passo2b-remover.png)

Se você não encontrar a camada, tudo bem: siga para o próximo passo.

## Passo 3. Cadastre o endereço da versão de testes

O QGIS precisa saber onde buscar o Feixe. Você faz isso uma vez só.

1. No menu do alto, clique em **Complementos** e depois em **Gerenciar e Instalar Complementos...**. Abre a janela **Complementos**.

    ![Menu Complementos com Gerenciar e Instalar Complementos... marcado](img/instalar/passo3a-menu.png)

2. Na coluna da esquerda dessa janela, clique em **Opções** (o último item, com a engrenagem amarela).
3. Marque a caixa **Show also Experimental Plugins** (está em inglês; em algumas versões aparece como **Mostrar também complementos experimentais**). Sem ela, a versão de testes não aparece.
4. Mais abaixo, em **Repositórios de Complementos**, clique no botão **Adicionar...** (com o sinal de mais verde).

    ![Opções, a caixa Show also Experimental Plugins e o botão Adicionar...](img/instalar/passo3b-opcoes.gif)

5. Na janela **Detalhes do repositório**, preencha:

    - **Nome:** `Feixe - Homologação`
    - **URL:** apague o `http://` que já vem no campo e cole `https://paschendale.github.io/feixe/plugins-hml.xml`

    Dica: selecione o endereço acima com o mouse, copie (Ctrl+C) e cole no campo (Ctrl+V). Um caractere errado e não funciona.

6. Clique em **OK**.

    ![Detalhes do repositório: Nome, URL e OK](img/instalar/passo3c-repositorio.gif)

O QGIS lê o endereço na hora. Em **Repositórios de Complementos**, a linha **Feixe - Homologação** aparece com a situação **conectado**.

![Lista de repositórios com Feixe - Homologação conectado](img/instalar/passo3d-conectado.png)

## Passo 4. Instale o Feixe

1. Na coluna da esquerda, clique em **Tudo** (o primeiro item, com as peças de quebra-cabeça azuis).
2. No campo de busca, no alto, digite **Feixe**.
3. Clique em **Feixe - Homologação** na lista. À direita aparece a faixa amarela "Este complemento possui uma versão experimental disponível" e o número da versão (por exemplo, 0.1.0-RC.10).
4. Clique no botão **Instalar Complemento Experimental** (embaixo, à direita, com o frasco azul) e espere terminar. Se em vez dele aparecer **Instalar Complemento**, a caixa do Passo 3.3 não foi marcada: volte a ela.
5. O QGIS mostra, numa faixa azul no alto da janela, **Complemento instalado corretamente**, e o Feixe já abre a janela de usuário e senha do Passo 5. Feche a janela **Complementos** no botão **Close** (ou **Fechar**).

![Tudo, busca por Feixe, Feixe - Homologação e Instalar Complemento Experimental](img/instalar/passo4-instalar.gif)

Nas versões mais novas do QGIS, os detalhes do Feixe mostram a **Versão disponível (estável)** em branco: é normal, a versão de testes só existe como experimental.

Se o Feixe não aparecer na lista, ou se a instalação der erro (por exemplo, a rede do trabalho bloqueia o endereço), instale pelo arquivo, como no passo seguinte.

## Passo 4 (alternativo). Instale pelo arquivo ZIP

Faça este passo só se o Passo 4 não funcionou.

1. No navegador, abra **[https://paschendale.github.io/feixe/baixar-hml.html](https://paschendale.github.io/feixe/baixar-hml.html)**. O download do arquivo `feixe-<versão>.zip` da versão de testes mais recente começa sozinho. Salve o arquivo no computador, sem abrir nem descompactar.

    Se o download não começar, abra a [página de versões](https://github.com/paschendale/feixe/releases), procure a primeira versão com **rc** no nome e, em **Assets**, clique em **feixe-<versão>.zip**.

2. No QGIS, clique em **Complementos** e depois em **Gerenciar e Instalar Complementos...**.
3. Na coluna da esquerda, clique em **Instalar a partir do ZIP** (a peça com um zíper).
4. Em **Arquivo ZIP**, clique no botão **…** (três pontinhos, à direita do campo) e escolha o arquivo que você baixou.
5. Clique em **Instalar Complemento**.

    ![Instalar a partir do ZIP, o botão … e Instalar Complemento](img/instalar/passo4z-zip.gif)

6. O QGIS mostra um **aviso de segurança** ("A instalação de um complemento de uma fonte não confiável..."). Clique em **Yes** (ou **Sim**).

    ![Aviso de segurança com Yes marcado](img/instalar/passo4z-aviso.png)

O Feixe instalado pelo arquivo avisa e se atualiza do mesmo jeito quando sai uma versão nova.

## Passo 5. Entre com o seu usuário e senha

Logo depois de instalar, o Feixe abre a janela **Feixe: usuário e senha**. Se ela não abrir, clique no primeiro botão da **barra do Feixe**, **Conectar ao Feixe** (<img src="icones/conectar.svg" alt="" width="20">, com um ponto cinza). Se você não vê a barra, clique com o botão direito numa área vazia das barras do alto e marque **Feixe**.

1. Digite o seu **usuário** e a sua **senha** do banco de dados, os mesmos de sempre.
2. Clique em **Testar e salvar**. O Feixe confere se a senha está certa antes de guardar; se der errado, ele diz o motivo.

    ![Janela Feixe: usuário e senha com Testar e salvar marcado](img/instalar/passo5-usuario-senha.png)

3. Na primeira vez, o QGIS pede para criar uma **senha mestra**. Ela protege as senhas guardadas no QGIS. Crie uma que você vá lembrar e **anote em lugar seguro**: o QGIS vai pedir essa senha mestra uma vez sempre que for aberto.

Quando der certo, o ponto do botão **Conectar ao Feixe** fica **verde**.

## Passo 6. Carregue as camadas do Feixe

1. Na barra do Feixe, clique em **Carregar as camadas do Feixe** (<img src="icones/camadas.svg" alt="" width="20">).
2. Espere alguns segundos. No painel **Camadas** aparece o grupo **Feixe**. Dentro dele, em **Execução**, ficam as suas cargas, separadas por atividade: **Minhas cargas** (as células que são suas para fazer) e **Meus lotes** (a moldura das folhas em que você tem cargas).

As suas cargas já estão lá, distribuídas pelo supervisor. Você não precisa pegar nem escolher nenhuma.

## Passo 7. Salve o projeto

No menu **Projeto**, clique em **Salvar** (ou aperte **Ctrl+S**). Assim, da próxima vez que você abrir o projeto, o grupo Feixe já vai estar lá e a camada antiga não volta.

![Menu Projeto com Salvar marcado](img/instalar/passo7-salvar.png)

## Pronto! Como trabalhar a partir de agora

1. Confira a atividade no botão de texto da barra do Feixe, por exemplo "Aquisição BC100 - Hidrografia · 2534-3 · 12/40": a atividade, a folha e quantas cargas você já concluiu nela. Se você tem mais de uma atividade, clique nesse botão para trocar.
2. Clique em **Próxima carga** (atalho **Alt+Shift+N**). O mapa vai até a carga, que fica com contorno magenta.
3. Faça o trabalho na carga normalmente, como você já faz.
4. Terminou a carga? Clique em **Concluir carga** (atalho **Alt+Shift+C**). O Feixe marca como concluída e já leva você para a próxima.
5. Uma carga precisa esperar (falta algo, tem uma dúvida para o supervisor)? Clique em **Pular carga** (atalho **Alt+Shift+P**). Ela volta depois.

Não precisa salvar nada no Feixe: cada conclusão é guardada na hora. Se a rede cair, continue trabalhando: o Feixe guarda no computador e envia sozinho quando a rede voltar.

Para saber mais, veja o guia [Para quem executa](executar.html).

O painel do Feixe abre no navegador pelo botão **Abrir o Feixe no navegador** (<img src="icones/abrir.svg" alt="" width="20">); ele só funciona enquanto o QGIS está aberto, porque é o próprio plugin que o serve. Siga para o guia do seu papel: [executar](executar.html), [avaliar](avaliar.html) ou [supervisionar](supervisionar.html).

## Atualizar

O Feixe confere sozinho, ao abrir o QGIS e de tempos em tempos, se há uma versão nova. Quando há, aparece um aviso no QGIS e no painel, e o botão **Atualizar o Feixe** entra na barra: um botão com esse texto, em relevo e laranja, ao lado do ícone do painel. O clique baixa e instala a versão nova sem reiniciar o QGIS: o Feixe sai e volta em alguns segundos, já atualizado, e recarrega sozinho as camadas do grupo Feixe, com os mesmos modos e o mesmo modo ligado. O mesmo acontece ao abrir um projeto salvo com camadas de uma versão anterior.

Algumas versões trazem correções sem as quais não dá para continuar. Nesse caso, a versão antiga fica bloqueada: os botões da barra se desligam, menos **Atualizar o Feixe** e o do painel. Nada se perde: o que você fez e ainda não foi enviado fica guardado no computador e vai para o banco pela versão nova. Sem internet, vale o último aviso que o Feixe leu; ele nunca bloqueia só por falta de rede.

Se o botão não conseguir instalar, a versão anterior continua funcionando: instale a versão nova pelo arquivo ZIP, como no Passo 4 (alternativo).

## Se algo der errado

| O que aconteceu | O que fazer |
|---|---|
| O Feixe não aparece na lista do Passo 4 | Volte ao Passo 3: confira se a caixa **Show also Experimental Plugins** está marcada e se o endereço foi colado sem erro, e se o repositório aparece **conectado**. Se ainda assim não aparecer, instale pelo arquivo ZIP (Passo 4 alternativo). |
| Só aparece o botão **Instalar Complemento**, ou a versão aparece em branco | A versão de testes é experimental: marque **Show also Experimental Plugins** (Passo 3) e use **Instalar Complemento Experimental**. |
| Não aparece a barra do Feixe | Clique com o botão direito numa área vazia das barras do alto do QGIS e marque **Feixe**. |
| "Não conectou" no Passo 5 | Confira usuário e senha. Fora da rede do trabalho o banco não responde: conecte-se à rede e tente de novo. |
| O ponto do botão Conectar está laranja | O Feixe está sem conexão com o banco. Você pode continuar trabalhando; ele envia tudo quando a conexão voltar. |
| O QGIS pede a senha mestra toda vez que abre | É normal: uma vez a cada vez que o QGIS é aberto. |
| O grupo Feixe aparece vazio ou sem as minhas cargas | Avise o supervisor: pode ser que ainda não haja cargas distribuídas para você. |
| O painel não abre | Confira se o QGIS está aberto e clique de novo em **Abrir o Feixe no navegador**. |

Em qualquer outra dúvida, chame o seu supervisor.
