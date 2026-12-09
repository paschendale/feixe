-- 014: etapa de CQ sem atividade não existe (D-211). Uma etapa de CQ sem medida a inspecionar não tem o que sortear: a
-- folha que entra nela fica parada, sem planos nem cargas. O editor de fluxos e a API já recusam; aqui a regra vale
-- também para quem escreve direto no banco (foi assim que a conversão do DF deixou o CQ do fluxo de nome local vazio).
-- A conferência é adiada para o fim da transação, porque a etapa é gravada antes das atividades dela, e roda quando a
-- etapa vira CQ ou quando sai uma atividade de uma etapa de CQ. Etapas que já estavam assim antes desta migração não
-- são recusadas até alguém mexer nelas. Compatível com PostgreSQL 9.6. Idempotente.

CREATE OR REPLACE FUNCTION mapcartacomp.f_cq_com_atividade() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_etapa integer;
    v_nome text;
BEGIN
    IF TG_TABLE_NAME = 'fluxo_etapa' THEN
        v_etapa := NEW.id;
    ELSE
        v_etapa := OLD.id_fluxo_etapa;
    END IF;
    SELECT fe.nome INTO v_nome
      FROM mapcartacomp.fluxo_etapa fe
     WHERE fe.id = v_etapa AND fe.fase = 'cq'
       AND NOT EXISTS (SELECT 1 FROM mapcartacomp.fluxo_etapa_atividade x WHERE x.id_fluxo_etapa = fe.id);
    IF FOUND THEN
        RAISE EXCEPTION 'a etapa de CQ % precisa de ao menos uma atividade (a medida a inspecionar)', v_nome
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END
$$;

DROP TRIGGER IF EXISTS t90_cq_com_atividade ON mapcartacomp.fluxo_etapa;
CREATE CONSTRAINT TRIGGER t90_cq_com_atividade AFTER INSERT OR UPDATE OF fase ON mapcartacomp.fluxo_etapa
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE PROCEDURE mapcartacomp.f_cq_com_atividade();

DROP TRIGGER IF EXISTS t90_cq_com_atividade ON mapcartacomp.fluxo_etapa_atividade;
CREATE CONSTRAINT TRIGGER t90_cq_com_atividade AFTER DELETE OR UPDATE OF id_fluxo_etapa
    ON mapcartacomp.fluxo_etapa_atividade
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE PROCEDURE mapcartacomp.f_cq_com_atividade();
