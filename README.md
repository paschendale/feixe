# Feixe

**Controle de cargas de trabalho para a produção cartográfica, dentro do QGIS.**

O Feixe é um plugin do QGIS para planejar, executar, controlar a qualidade e acompanhar a produção cartográfica do IBGE. Ele divide o trabalho em cargas pequenas e padronizadas, mostra a cada pessoa o que é dela no mapa em que ela já trabalha e dá ao supervisor uma visão clara de quem está com o quê, em que etapa está cada lote e o que espera uma decisão. Funciona com e sem rede.

**[Manual do Feixe](https://paschendale.github.io/feixe/)** · [Instalação](https://paschendale.github.io/feixe/instalar.html) · [Versões](https://github.com/paschendale/feixe/releases)

## O que ele faz

- **Cargas de trabalho na grade estatística.** Cada carga é uma célula inteira da grade estatística oficial, com área igual em todo o país e geocódigo nacional, no tamanho da atividade (5 km para hidrografia, 2,5 km para áreas edificadas). O andamento fica comparável entre pessoas, temas e regiões.
- **Lotes: folhas e áreas livres.** O trabalho se organiza em folhas da articulação 1:100.000 ou em lotes livres (bacias, municípios, qualquer polígono), criados de uma seleção no QGIS, com as cargas geradas na hora.
- **Fluxos configuráveis.** Cada equipe monta o seu fluxo por projeto e tema (aquisição, controle de qualidade, revisão, correção de inspeção, correção topológica, envio à inspeção externa). O supervisor decide cada passo; o Feixe mostra o que está pronto e sugere, sem andar sozinho.
- **Distribuição e filas.** O supervisor entrega cargas a cada pessoa e deixa uma fila de lotes por atividade (a produção e cada tema de controle de qualidade, cada uma com a sua ordem); quando um lote acaba, o próximo daquela atividade chega sozinho. A tela de filas mostra, para cada pessoa e atividade, o lote atual seguido da fila, com as amostras de controle de qualidade por elemento, e aponta quem está sem carga e sem fila. Na tela da equipe, quem está sem carga vai direto para a escolha de lotes da sua fila. O que está na fila de alguém já tem destino: no mapa aparece na cor da pessoa, hachurado, e nenhuma contagem o trata como a atribuir. A equipe vem dos perfis do sistema de controle; quem tem perfil mas não trabalha na equipe sai das escolhas sem perder o acesso, e sub-equipes dizem quem faz cada etapa, para a sugestão sair delas primeiro.
- **Execução no próprio mapa.** Próxima carga, concluir, pular e desfazer a conclusão direto da barra do QGIS, com atalhos de teclado e uma simbologia que não esconde a imagem. A barra mostra a atividade em que a pessoa está, com o lote e o andamento, e a próxima carga não salta para outra atividade sem avisar: com várias atividades em paralelo na gerência, cada um sabe o que tem a fazer. Quando uma atividade acaba e há trabalho em outra, o Feixe leva a pessoa para ela com um aviso que diz para onde ela vai; quando acaba tudo, os botões de carga ficam esmaecidos e voltam sozinhos quando chega mais, inclusive numa atividade nova. No controle de qualidade vale o mesmo para o elemento avaliado, com uma camada de amostras e uma de ocorrências que mostram só ele e dizem no nome qual é. As camadas são carregadas por modo de trabalho (executar, avaliar, supervisionar), e a supervisão carrega da CCAR só a atividade que está à vista.
- **Controle de qualidade pelo manual de amostragem.** Planos por elemento de qualidade (comissão, omissão, nome geográfico, classificação, consistência topológica), com tamanho de amostra pelo nível de inspeção e pelo limite de qualidade aceitável, sorteio sem repetir células, avaliação conforme ou não conforme, ocorrências no mapa (inclusive de outro elemento visto durante a avaliação, só para a correção), que o avaliador apaga pela edição da própria camada enquanto o controle de qualidade está aberto, resultado contra o número de aceitação, com a conta à vista, e nível de conformidade contra a fração crítica. A supervisão acompanha o controle de qualidade de um fluxo inteiro, folha por folha, mesmo depois de aprovar ou mandar para nova revisão. Trocar a régua no fluxo recalcula o número de aceitação das folhas em controle de qualidade, sem novo sorteio, se o supervisor quiser.
- **Revisão às cegas e correção de inspeção.** A revisão seguinte é feita por outra pessoa, sem ver as ocorrências anteriores, salvo decisão do supervisor. Na correção de inspeção, a equipe varre e trata cada ocorrência.
- **Offline de verdade.** Quem executa e quem avalia continuam trabalhando sem rede; o Feixe guarda tudo localmente e sincroniza em segundo plano quando a conexão volta, com cada conflito registrado para o supervisor.
- **Modo Offline.** Para quem o supervisor libera na tela Equipe, um clique converte as folhas da fila numa pasta, que pode ser um pendrive, com a cópia do projeto, os arquivos que ele usa, as feições das folhas e as cargas, para editar o mapa em outro computador ou sem a rede do IBGE. A pasta leva o nome da atividade e a data (*Hidrografia - Offline - 2026-12-15*), e a barra mostra as folhas, as edições e as cargas concluídas. Na volta, **Enviar edições** manda tudo de uma vez, em qualquer computador na rede, depois de mostrar o que vai e pedir uma escolha quando a mesma feição mudou também na base; em seguida abre o projeto original e manda a pasta, renomeada para *Sincronizado*, para a Lixeira. Se algo falhar, nada se perde: a pasta continua como está. Passo a passo no [manual](https://paschendale.github.io/feixe/modo-offline.html).
- **Status nacional.** Cada lote tem, além da etapa local, um status comum a todas as equipes, para a visão de conjunto.

## Como funciona

O Feixe tem duas janelas: a **barra**, dentro do QGIS, com as ações de alta frequência, e o **painel**, no navegador, para planejar, distribuir, acompanhar e decidir. O painel é servido pelo próprio plugin, só para o computador local, e abre no navegador padrão.

```mermaid
flowchart LR
    subgraph Estação
        B[Barra do Feixe no QGIS]
        P[Painel no navegador]
        S[Servidor local do plugin]
        W[(Cópia local do trabalho)]
        B --- S
        P --- S
        S --- W
    end
    W <-->|sincronização em segundo plano| C[(Banco central)]
```

- O trabalho de cada pessoa fica numa cópia local (GeoPackage). As ações gravam nela primeiro e vão ao banco central em segundo plano, por isso a barra responde na hora, com ou sem rede.
- Usuários, perfis e projetos vêm do cadastro que já existe no sistema de gerenciamento de bases cartográficas. O Feixe não tem cadastro paralelo: o papel de cada pessoa (quem executa, quem avalia, supervisor, gerente) vem do perfil dela. Os perfis são cumulativos: quem avalia também executa, e o supervisor também avalia e executa.
- O banco do Feixe roda em PostgreSQL com PostGIS e é compatível também com as versões mais antigas usadas nas gerências estaduais.

## Instalação

Requisitos: QGIS 3.22 ou mais novo (Windows ou macOS) e usuário e senha do banco de dados cartográfico. Nada mais a instalar: o Feixe usa só o que vem com o QGIS.

1. Em **Complementos › Gerenciar e Instalar Complementos... › Opções**, marque **Show also Experimental Plugins** e, em **Repositórios de Complementos › Adicionar...**, cadastre o endereço `https://paschendale.github.io/feixe/plugins-hml.xml`.
2. Em **Tudo**, procure **Feixe - Homologação** e clique em **Instalar Complemento Experimental**. Se o endereço não funcionar, baixe o arquivo em `https://paschendale.github.io/feixe/baixar-hml.html` e use **Instalar a partir do ZIP**.
3. Na barra do Feixe, clique em **Conectar ao Feixe** e informe usuário e senha.

O Feixe avisa quando há versão nova e se atualiza pelo botão **Atualizar o Feixe**, na barra ou no painel; depois de atualizar, recarrega sozinho as camadas do grupo Feixe. Quando uma versão traz correção indispensável, a anterior fica bloqueada até atualizar, sem perder o que ainda não foi enviado.

O passo a passo completo, com imagens de cada tela, a senha mestra do QGIS, a instalação pelo arquivo ZIP e a atualização, está no [manual](https://paschendale.github.io/feixe/instalar.html).

## Segurança e privacidade

- O painel só responde no próprio computador (`127.0.0.1`), com um token por sessão.
- A senha fica no gerenciador de autenticação do QGIS, protegida pela senha mestra. Não há senha em arquivo nem no código.
- O acesso ao banco segue os papéis que já existem nele: cada pessoa vê e altera só o que o perfil dela permite.
- O Feixe guarda na estação, em `.feixe/diagnostico` na pasta do usuário, um registro para entender falhas: o log do Feixe (sem senha, token nem dados de conexão), as versões do Feixe, do QGIS e do sistema e, se o QGIS fechar com erro, o que cada parte do programa fazia na hora. Nada disso sai da estação sozinho: **Exportar diagnóstico**, no menu Complementos › Feixe, salva um ZIP para mandar ao suporte quando a pessoa quiser.

## Banco de dados

Os scripts do banco e o roteiro de aplicação para administradores estão em [`feixe/db`](feixe/db/README-DBA.md).

## Licença

[GPL-3.0](LICENSE).
