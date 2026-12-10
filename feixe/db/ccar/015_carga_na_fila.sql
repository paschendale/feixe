-- 015: cargas da unidade para o supervisor no QGIS (camadas Cargas por responsável e Cargas a atribuir, D-102), agora
-- com a fila. As cargas de uma folha enfileirada ficam sem responsável até a pessoa puxá-la; sem a fila, a camada
-- Cargas a atribuir as mostrava como livres. `na_fila_de` (a conta) e `na_fila_de_nome` dizem de quem é a fila, só nas
-- cargas sem responsável e pendentes de uma passagem que está na fila de alguém (no máximo uma por passagem,
-- `fila_folha_aguardando_uq`). Item da fila sem nada a atribuir não marca carga nenhuma.
--
-- Só leitura, com o nome do responsável, a folha, a atividade e a etapa, para o formulário e a dica do mapa. A RLS por
-- UF da CCAR vale aqui como na tabela. A view saiu do 007 para cá: `CREATE OR REPLACE` só acrescenta colunas no fim,
-- então quem já tinha a view do 007 fica com os GRANTs dela. Compatível com PostgreSQL 9.6. Idempotente.

CREATE OR REPLACE VIEW mapcartacomp.vw_carga_supervisao AS
SELECT c.id,
       c.uuid,
       c.uf,
       c.id_lote_etapa,
       le.id_lote,
       c.id_atividade,
       c.id_cq_plano,
       c.responsavel,
       u.nom_usuario::text AS responsavel_nome,
       mapcartacomp.f_rotulo(l.tipo, l.nome, le.revisao) AS folha_revisao,
       t.nome AS tema,
       at.nome AS atividade,
       fe.nome AS etapa,
       fe.fase,
       le.situacao AS situacao_etapa,
       c.geocodigo,
       c.concluido,
       c.concluido_em,
       c.criado_em,
       c.geom,
       f.responsavel AS na_fila_de,
       coalesce(uf.nom_usuario::text, f.responsavel) AS na_fila_de_nome
  FROM mapcartacomp.carga_trabalho c
  JOIN mapcartacomp.lote_etapa le ON le.id = c.id_lote_etapa
  JOIN mapcartacomp.lote l ON l.id = le.id_lote
  JOIN mapcartacomp.tema t ON t.id = l.id_tema
  JOIN mapcartacomp.fluxo_etapa fe ON fe.id = le.id_fluxo_etapa
  JOIN mapcartacomp.atividade at ON at.id = c.id_atividade
  LEFT JOIN mapcartctrl.t_usuario u ON u.nom_contausuario = c.responsavel
  LEFT JOIN mapcartacomp.fila_folha f
         ON f.id_lote_etapa = c.id_lote_etapa AND f.atribuida_em IS NULL
        AND c.responsavel IS NULL AND NOT c.concluido
  LEFT JOIN mapcartctrl.t_usuario uf ON uf.nom_contausuario = f.responsavel;
