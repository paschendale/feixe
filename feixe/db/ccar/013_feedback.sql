-- 013: Feedback do CQ (D-208): a ocorrência vai para quem fez a carga da atividade inspecionada. Compatível com
-- PostgreSQL 9.6. Idempotente. Não muda dado nenhum: as ocorrências já registradas ficam com a carga avaliada que
-- têm (recalcular as que ainda esperam a ciência é opção à parte, ver o PR).
--
-- Antes, a carga avaliada era a de menor id que contém o ponto na passagem avaliada, de qualquer atividade da etapa.
-- Numa etapa com mais de uma atividade, ou com uma carga do lote inteiro (atividade manual) ao lado das da grade, a
-- ocorrência podia cair na carga de outra atividade, ou numa sem dono, e quem errou não recebia nada para dar
-- ciência. Agora, entre as cargas que contêm o ponto na passagem mais recente da mesma revisão, a preferida é:
-- (1) a de uma atividade que trabalha as camadas inspecionadas pela atividade de CQ da amostra (atividade_camada);
-- (2) a que tem responsável; (3) a da grade (com geocódigo) antes da carga do lote inteiro; (4) a de menor id, para o
-- resultado ser sempre o mesmo.

CREATE OR REPLACE FUNCTION mapcartacomp.f_carga_avaliada(p_lote_etapa integer, p_geom geometry, p_carga_cq integer)
RETURNS integer
LANGUAGE sql STABLE AS $$
    SELECT c.id
      FROM mapcartacomp.lote_etapa cq
      JOIN mapcartacomp.lote_etapa le ON le.id_lote = cq.id_lote AND le.revisao = cq.revisao AND le.id <> cq.id
                                     AND le.situacao <> 'pulada'
      JOIN mapcartacomp.fluxo_etapa fe ON fe.id = le.id_fluxo_etapa AND fe.conta_revisao
      JOIN mapcartacomp.carga_trabalho c ON c.id_lote_etapa = le.id AND c.id_cq_plano IS NULL
     WHERE cq.id = p_lote_etapa AND c.geom && p_geom AND ST_Intersects(c.geom, p_geom)
     ORDER BY le.instancia DESC,
              EXISTS (SELECT 1
                        FROM mapcartacomp.carga_trabalho q
                        JOIN mapcartacomp.atividade_camada aq ON aq.id_atividade = q.id_atividade
                        JOIN mapcartacomp.atividade_camada ap ON ap.camada = aq.camada
                       WHERE q.id = p_carga_cq AND ap.id_atividade = c.id_atividade) DESC,
              c.responsavel IS NOT NULL DESC,
              c.geocodigo IS NOT NULL DESC,
              c.id
     LIMIT 1
$$;

COMMENT ON FUNCTION mapcartacomp.f_carga_avaliada(integer, geometry, integer) IS
    'Carga de produção que a ocorrência aponta (D-208): a que contém o ponto na passagem avaliada pela passagem de CQ '
    '(mesma revisão), preferindo a atividade que trabalha as camadas da atividade de CQ da amostra, com responsável e '
    'pela grade.';

-- A de dois argumentos continua para quem já a chama (a conversão do DF), sem a amostra.
CREATE OR REPLACE FUNCTION mapcartacomp.f_carga_avaliada(p_lote_etapa integer, p_geom geometry) RETURNS integer
LANGUAGE sql STABLE AS $$
    SELECT mapcartacomp.f_carga_avaliada(p_lote_etapa, p_geom, NULL::integer)
$$;

CREATE OR REPLACE FUNCTION mapcartacomp.f_inspecao_passagem() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_lote integer;
BEGIN
    -- OLD só é lido em UPDATE: no 9.6, ler OLD num INSERT é erro.
    IF NEW.id_lote_etapa IS NULL AND NEW.id_carga_trabalho IS NOT NULL THEN
        SELECT c.id_lote_etapa INTO NEW.id_lote_etapa
          FROM mapcartacomp.carga_trabalho c
         WHERE c.id = NEW.id_carga_trabalho AND c.id_cq_plano IS NOT NULL;
    END IF;
    -- Elemento: o da atividade da carga de CQ, quando não veio.
    IF NEW.elemento IS NULL AND NEW.id_carga_trabalho IS NOT NULL THEN
        SELECT mapcartacomp.f_elemento_nome(a.id_medidadequalidade) INTO NEW.elemento
          FROM mapcartacomp.carga_trabalho c JOIN mapcartacomp.atividade a ON a.id = c.id_atividade
         WHERE c.id = NEW.id_carga_trabalho;
    END IF;
    IF NEW.id_lote_etapa IS NOT NULL THEN
        SELECT id_lote INTO v_lote FROM mapcartacomp.lote_etapa WHERE id = NEW.id_lote_etapa;
        IF v_lote IS DISTINCT FROM NEW.id_lote THEN
            RAISE EXCEPTION 'a passagem % não é do lote % da ocorrência', NEW.id_lote_etapa, NEW.id_lote
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    -- Carga avaliada: derivada quando não veio; num UPDATE que muda o ponto ou a passagem sem mexer nela, de novo.
    IF NEW.id_lote_etapa IS NOT NULL AND (
           (TG_OP = 'INSERT' AND NEW.id_carga_avaliada IS NULL)
        OR (TG_OP = 'UPDATE' AND NEW.id_carga_avaliada IS NOT DISTINCT FROM OLD.id_carga_avaliada
            AND (NEW.id_carga_avaliada IS NULL OR NOT ST_Equals(NEW.geom, OLD.geom)
                 OR NEW.id_lote_etapa IS DISTINCT FROM OLD.id_lote_etapa))) THEN
        NEW.id_carga_avaliada := mapcartacomp.f_carga_avaliada(NEW.id_lote_etapa, NEW.geom, NEW.id_carga_trabalho);
    END IF;
    RETURN NEW;
END
$$;

-- Ciência de erros por atividade (D-212): a ocorrência pede o Ciente a quem fez a carga avaliada só quando a atividade
-- dessa carga tem ciência. O valor inicial liga a ciência em tudo e a desliga nas atividades de Hidrografia, onde a
-- GGC-DF não dá ciência de erros; depois, quem muda é o gerente, no Catálogo. A carga inicial só roda quando a coluna
-- nasce: reaplicar a migração não desfaz o que o gerente mudou.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'mapcartacomp' AND table_name = 'atividade' AND column_name = 'ciencia') THEN
        ALTER TABLE mapcartacomp.atividade ADD COLUMN ciencia boolean NOT NULL DEFAULT true;
        UPDATE mapcartacomp.atividade a SET ciencia = false
          FROM mapcartacomp.tema t WHERE t.id = a.id_tema AND t.nome = 'Hidrografia';
    END IF;
END
$$;

COMMENT ON COLUMN mapcartacomp.atividade.ciencia IS
    'Ciência de erros (D-212): as ocorrências do CQ que apontam uma carga desta atividade pedem o Ciente a quem a fez.';
