---
titulo: Para quem avalia
ordem: 5
---

# Para quem avalia

Quem tem amostras de controle de qualidade ganha o modo **Avaliar** nas camadas e os botões de avaliação na barra. Eles só aparecem quando o grupo de controle de qualidade está no projeto.

## Avaliar amostras

1. **Carregar as camadas do Feixe** e, na seta, o modo **Avaliar** (Alt+Shift+Q).
2. Confira o elemento no botão de texto da barra, por exemplo "CQ · Hidrografia · Omissão · 2534-1 · 7/20 amostras": o tema, o elemento, o lote e quantas das suas amostras desse elemento você já avaliou nele.
3. **Próxima amostra** (Alt+Shift+M) dá zoom na sua próxima amostra pendente desse elemento.
4. Avalie a célula:
   - **Conforme** (Alt+Shift+K) grava e vai para a próxima;
   - **Não conforme** (Alt+Shift+X) pede uma observação curta, opcional, e vai para a próxima.
5. Para marcar onde está o problema, **Registrar ocorrência** (Alt+Shift+O) liga uma ferramenta de ponto: clique dentro da amostra e escreva a anotação. Quando o lote tem plano de CQ para mais de um elemento, o diálogo também pede o **Elemento**, já com o da amostra marcado. A ferramenta fica ligada para a próxima ocorrência; Esc desliga.
6. Para apagar uma ocorrência registrada por engano, ligue a edição da camada **Ocorrências**, selecione o ponto, apague a feição (Delete) e salve a edição. Na mesma edição dá para mudar a anotação pela tabela de atributos ou pelo formulário. Vale só para as ocorrências que você registrou e enquanto a etapa de CQ do lote estiver aberta; as outras mudanças (mover o ponto, criar ponto pela edição) são desfeitas com um aviso.

Se durante a avaliação você vir um erro de outro elemento (por exemplo, um erro de comissão enquanto avalia a acurácia temporal), escolha esse elemento no diálogo. A ocorrência fica só no ponto: não conta em nenhuma amostra, não muda a conformidade e vai para a correção de inspeção e para a ciência de quem fez a carga, como as outras. Ela aparece na hora na camada **Ocorrências** do elemento que você está avaliando.

Cada amostra é de um elemento de qualidade. Uma mesma célula pode ser amostra de vários elementos, e cada um é avaliado à parte.

## Um elemento por vez

Você avalia um elemento de cada vez: **Próxima amostra**, **Conforme** e **Não conforme** andam só no elemento do botão da barra, sem saltar para outro elemento ou outro tema, e a ocorrência registrada vai para a amostra desse elemento, salvo se você escolher outro elemento no diálogo. Em **Feixe › Controle de qualidade** há uma camada de cada: **Ocorrências**, **Amostras** e **Meus lotes**. Elas mostram só o elemento ativo, e o nome delas diz qual é (por exemplo "Amostras · Hidrografia · Omissão"); a amostra atual traz escrito "Avaliando: Omissão". Assim a simbologia de um elemento nunca fica por baixo da de outro. Para trocar, clique no botão (ou **Trocar de atividade**, Alt+Shift+A): a lista mostra os seus elementos e quantas amostras faltam em cada um, e as três camadas passam para o elemento escolhido. Com uma ocorrência em edição, salve ou descarte antes de trocar. Quando o elemento acaba, o Feixe avisa em quais ainda há amostras; a troca é sempre sua.

## Quem avalia o quê

O supervisor distribui as amostras por proporção entre os avaliadores: cada pessoa recebe uma fatia de cada elemento. Ninguém avalia o próprio trabalho: quem fez a aquisição de um lote não recebe amostras desse lote.

## No painel

**Execução › Minhas amostras** mostra as suas amostras por lote e elemento, com o andamento de cada uma, e leva o mapa até elas. As avaliações e ocorrências funcionam offline como as cargas.
