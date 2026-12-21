"""Base cartográfica offline dentro do projeto QGIS (Modo Offline e Enviar edições na barra do Feixe).

O operador leva para um GeoPackage as camadas de banco do projeto que ele já usa, recortadas pelas folhas da fila
dele com 4 km em volta, trabalha sem conexão e devolve as alterações quando o banco volta a responder. Nada é
bloqueado no banco: os choques são resolvidos na volta, feição por feição.

- `valores`: forma canônica dos valores e hash da linha (puro Python).
- `diferencas`: o que mudou no pacote e no banco desde a saída, comparando com o retrato (puro Python).
- `pacote`: o GeoPackage do pacote (manifesto, retrato, escolhas) lido e escrito pelo sqlite3.
- `registro`: os trabalhos offline não devolvidos (uma entrada por pasta portátil), em `~/.feixe` (puro Python).
- `portatil`: a pasta portátil: `feixe/pacote.json`, a cópia do workspace e a validação ao abrir (puro Python).
- `pastas`: os insumos de arquivo do projeto na pasta portátil: inventariar, copiar e repontar.
- `banco`: leitura das linhas no banco e o ensaio/gravação do Devolver, pelo psycopg2.
- `marca`: a marca de pacote devolvido no `mapcartacomp.sync_log`, para a base nunca voltar duas vezes.
- `devolucao`: o Devolver da pasta portátil (base primeiro, depois as cargas), o estado e a retomada (puro Python).
- `resumo`: o resumo do fim do Devolver, por folha (puro Python).
- `projeto`: o que toca o QGIS: detectar as camadas, a área, copiar, trocar a fonte e o indicador.
- `dialogos`: os diálogos Qt (Modo Offline, Enviar edições, Escolher).
- `controle`: liga tudo à barra e ao plugin.

Ligado pela chave `recursos.BASE_OFFLINE`; o Modo Offline aparece para quem o supervisor liberou na Equipe.
"""
