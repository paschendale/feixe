# Bateria de ponta a ponta da base offline

Prova, contra o banco de dev, que o Modo Offline e o Devolver funcionam em cada atividade do projeto 5 e em cada modelo de carga (grade, amostra de CQ, manual da folha inteira, lote livre, folha esperando na fila e o envio à GCQ, sem cargas), com capturas dos diálogos e do mapa.

Cada cenário é um tema vivido na folha 2530 como o supervisor e a equipe fariam: o supervisor monta o trabalho pelas funções do próprio Feixe (nova passagem, cargas da grade, atribuir, fila, lote livre), pessoas de teste sincronizam, montam o grupo Feixe, escolhem o modo e a atividade, trabalham offline, editam no pacote e devolvem. Os diálogos são respondidos por roteiro (a pasta onde salvar o trabalho offline, aceitar, Ainda não, Corrigir, Desfazer a minha alteração, escolher a versão de um conflito, a senha da conta do pacote, o botão do resumo do Devolver).

O Modo Offline monta a pasta portátil no "pendrive" da pessoa (uma pasta no temporário) e a sessão segue na cópia do projeto dentro dela; o Devolver termina no resumo e no fim do envio: o Feixe abre o projeto original (ou um em branco, se ele não está naquele computador), renomeia a pasta para `<Atividade> - Sincronizado - <data>` e a manda para a Lixeira, que na bateria é uma pasta no temporário (nada vai para a Lixeira do computador).

`cenario_duas_maquinas.py` leva a pasta de um computador a outro. Cada computador é uma `Maquina` de `comum.py`: um disco próprio no temporário (o das outras fica escondido enquanto ela está ativa: o projeto original de A não existe em B), a raiz `~/.feixe` nele e a conta configurada no Feixe dele (a da pessoa, outra ou nenhuma). Rodada 1: A leva; B, sem conta, abre a pasta, conclui uma carga, registra uma ocorrência e edita a base; A trabalha online em outra carga ao mesmo tempo; B devolve com a senha da conta do pacote; uma cópia velha da pasta é recusada. Rodada 2: A leva de novo; B2, com outra conta configurada, trabalha na pasta; A devolve. Ele usa as contas do `nome_local`: roda depois dele, nunca ao mesmo tempo.

## Como rodar

No Mac, com o QGIS-LTR, o `.dev.env` da raiz apontando para o banco de dev e a senha das contas de teste na variável `FEIXE_SENHA_TESTE` (ou numa linha de mesmo nome no `.dev.env`). Para usar outro banco sem mexer no `.dev.env`, defina `FEIXE_GGC` com a URL dele:

```
/Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 scripts/dev/base_offline/rodar.py            # todos
/Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 scripts/dev/base_offline/rodar.py nome_local # um
/Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 scripts/dev/base_offline/rodar.py duas_maquinas
/Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 scripts/dev/base_offline/cenario_nome_local.py
```

A saída vai para `$FEIXE_BATERIA_SAIDA` (padrão `$TMPDIR/feixe-bateria`): `resultados/<cenario>.json` e `.md`, `resultados/consolidado.md` e `capturas/<cenario>/`. Cada passo é uma linha: ok, falha (com o erro exato), bloqueado (falta algo no dev, como o kit `ccar` ou uma migração) ou n/a (com o motivo).

## O que precisa no dev

- As migrações de `feixe/db/ccar` aplicadas (o cenário avisa quais faltam).
- O que os gatilhos do SGBC leem e o backup da homologação não traz: o schema `ccar` com a view `mapcartctrl.v_edgv_categoria_classe`, a role `role_bngb_atua`, as tabelas do `bngb` e do `bngb_interface` que o gatilho consulta e o schema de histórico da base (`bc100ggcdf_hist`). Sem eles a edição na base é recusada, e o passo sai como bloqueado com o nome do que falta.
- As contas de teste do DF com perfil no projeto 5. Cada cenário pega as suas por perfil, em ordem fixa e sem repetir as de outro cenário, então até três podem rodar ao mesmo tempo (o `duas_maquinas` divide as contas com o `nome_local`).

## Limpeza

Cada cenário guarda um retrato das linhas que pode tocar (as do Feixe pelos lotes e pelas contas dele, e as feições da base das suas camadas) e, no fim, desfaz tudo como administrador, sem disparar gatilhos, e confere que o retrato voltou igual. O resultado vai na última linha da tabela.

## Escrever um cenário

Leia `comum.py` (a API está nas docstrings) e `cenario_nome_local.py` (o exemplo; `cenario_duas_maquinas.py` para mais de um computador). Nunca escreva conta, nome de pessoa, host ou senha em arquivo: as contas são escolhidas em tempo de execução e aparecem como "Pessoa N" nas capturas e nos resultados (o nome do computador vira "computador" e o temporário, `<temp>`, também nos campos de texto dos diálogos).
