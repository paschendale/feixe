---
titulo: Sem rede e sincronização
ordem: 7
---

# Sem rede e sincronização

O Feixe guarda no computador de cada pessoa uma cópia do trabalho dela: as cargas, a fila, as amostras e as ocorrências. Tudo o que quem executa ou avalia faz é gravado primeiro nessa cópia, e o Feixe envia ao banco em segundo plano. Por isso a barra responde na hora, com ou sem rede.

## Sem rede

- O ponto do botão **Conectar** fica laranja e o QGIS avisa que o Feixe está offline.
- Quem executa e quem avalia continuam trabalhando normalmente: próxima carga, concluir, pular, desfazer, avaliar, registrar ocorrência, tratada.
- O que é feito fica guardado e vai quando a conexão voltar. O Feixe testa a conexão sozinho a cada minuto.
- A supervisão precisa do banco: sem ele, o painel avisa e mostra só o que é da execução.

## Sincronizar

A sincronização é automática. **Sincronizar agora** (Alt+Shift+V) força uma rodada: envia o que você fez e traz o que mudou (cargas novas, a sua fila, redistribuições).

Se o supervisor tirou uma carga da sua mão, ela some do seu mapa na próxima sincronização.

## Quando há conflito

Se a mesma carga mudou no banco e no seu computador, vale a ação mais recente, pela hora em que foi feita (não pela hora em que chegou). Se uma ação sua não vale mais (por exemplo, a etapa foi encerrada enquanto você estava offline), o Feixe desfaz a sua cópia e avisa no Início do painel. Todos os casos ficam registrados para o supervisor.

## A base cartográfica offline

As cargas funcionam sem rede desde sempre, mas a base que você edita (as camadas do banco cartográfico no seu projeto) não: sem o banco, ela não abre. **Trabalhar offline** leva essa base para o seu computador antes de você sair da rede, e **Devolver** grava no banco o que você mudou quando voltar.


### Levar

1. Salve as edições das camadas da base.
2. Clique em **Trabalhar offline** (Alt+Shift+B), no fim da barra do Feixe.
3. O Feixe mostra a área (as folhas da sua fila, ou das suas amostras no modo **Avaliar**, com 4 km em volta) e as camadas do banco que estão no projeto, com quantas feições de cada uma estão na área. Camadas de consulta ou só leitura vão para consulta.
4. Clique em **Levar para offline**. Se o projeto nunca foi salvo, o Feixe pede onde salvar.

As camadas continuam no projeto com o mesmo nome, estilo, formulário e rótulos; só passam a ler um arquivo no seu computador. Um ícone na árvore de camadas marca as que estão offline, e a barra mostra uma etiqueta laranja: *Offline · 4 folhas · 37 alterações*. A área não é bloqueada: outras pessoas podem continuar editando no banco.

Se você fechar o QGIS sem salvar o projeto, nada se perde: ao abrir o projeto de novo, o Feixe pergunta se você quer voltar ao trabalho offline, com as alterações.

### Devolver

Quando o banco volta a responder, aparece o botão verde **Devolver** (Alt+Shift+D). Antes disso, o Feixe já testa em segundo plano o que o banco aceitaria, e a etiqueta conta o que ele não aceita.

O Devolver mostra, por camada, as feições novas, alteradas e apagadas, e o que mudou no banco desde a saída. Tudo é gravado numa só transação, com o seu login, para os gatilhos e o histórico do banco registrarem você. Se algo falhar, nada fica pela metade e o pacote continua como está. Depois, as camadas voltam a ler o banco.

### Conflitos

Se outra pessoa mudou (ou apagou) no banco uma feição que você também mudou, o Feixe mostra as duas versões lado a lado e pergunta qual fica. **Ver no mapa** mostra a feição no lugar. O Devolver só grava quando todos os conflitos têm escolha. Se outra pessoa mudar uma feição no exato momento da gravação, nada é gravado e o conflito novo aparece para você escolher.

### Quando o banco não aceita

O banco tem regras próprias (por exemplo, uma localidade validada no BNGB só se apaga por uma função específica). Quando uma alteração sua quebra uma regra, o Feixe mostra a frase do banco, feição por feição, com duas saídas:

- **Corrigir**: o Feixe seleciona a feição e mostra no mapa; corrija e clique em Devolver de novo.
- **Desfazer a minha alteração**: aquela alteração não vai ao banco; o resto vai.

As escolhas e as recusas ficam registradas no histórico de sincronização.
