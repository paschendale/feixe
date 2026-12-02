-- 009: universo do sorteio do CQ por área: grade completa ou grade filtrada pelas camadas da atividade (D-187); base
-- cartográfica de cada projeto e UF; CQ de Posição Geográfica de Localidade e CQ de ADE na grade de 2,5 km.
-- Compatível com PostgreSQL 9.6. Idempotente.

-- Grade completa: todas as células do nível com centroide no lote. Grade filtrada: só as que contêm ao menos uma feição
-- das camadas da atividade (atividade_camada), lidas na base cartográfica do projeto e da UF do lote.
ALTER TABLE mapcartacomp.atividade ADD COLUMN IF NOT EXISTS universo text NOT NULL DEFAULT 'grade_completa';
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'atividade_universo_check'
                      AND conrelid = 'mapcartacomp.atividade'::regclass) THEN
        ALTER TABLE mapcartacomp.atividade ADD CONSTRAINT atividade_universo_check
            CHECK (universo IN ('grade_completa', 'grade_filtrada'));
    END IF;
END
$$;
COMMENT ON COLUMN mapcartacomp.atividade.universo IS
    'Universo do sorteio do CQ por área: grade_completa (células com centroide no lote) ou grade_filtrada (só as que '
    'contêm feições das camadas da atividade, na base cartográfica do projeto e da UF).';

-- Onde ficam as camadas da base cartográfica de cada projeto e UF, no mesmo banco do mapcartacomp.
CREATE TABLE IF NOT EXISTS mapcartacomp.base_cartografica (
    cod_projeto integer NOT NULL REFERENCES mapcartctrl.t_projeto (cod_projeto),
    uf char(2) NOT NULL CHECK (uf ~ '^[A-Z]{2}$'),
    esquema text NOT NULL CHECK (esquema ~ '^[a-z_][a-z0-9_]*$'),
    criado_em timestamptz NOT NULL DEFAULT now(),
    criado_por text NOT NULL DEFAULT CURRENT_USER,
    PRIMARY KEY (cod_projeto, uf)
);
COMMENT ON TABLE mapcartacomp.base_cartografica IS
    'Schema das camadas da EDGV de cada projeto e UF, no mesmo banco (ex.: BC100 no DF, bc100ggcdf_base). Usado pela '
    'grade filtrada do CQ.';

-- BC100 no DF, onde o schema existe neste banco (homologação no banco da GGC-DF).
INSERT INTO mapcartacomp.base_cartografica (cod_projeto, uf, esquema)
SELECT p.cod_projeto, 'DF', 'bc100ggcdf_base'
  FROM mapcartctrl.t_projeto p
 WHERE p.nom_projeto = 'BC100' AND EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'bc100ggcdf_base')
ON CONFLICT DO NOTHING;

DO $$
DECLARE
    v_projeto integer;
BEGIN
    SELECT cod_projeto INTO v_projeto FROM mapcartctrl.t_projeto WHERE nom_projeto = 'BC100';
    IF v_projeto IS NULL THEN
        RAISE EXCEPTION 'projeto BC100 ausente em mapcartctrl.t_projeto';
    END IF;

    -- Elementos locais do CQ de localidade (fora do núcleo da GCQ), com a fração crítica dos outros.
    INSERT INTO mapcartacomp.cq_elemento (id_medidadequalidade, nucleo, fracao_critica, ordem)
    SELECT m.id, false, 4, o.ordem
      FROM (VALUES ('Acurácia Posicional', 11), ('Acurácia Temática', 12)) o (nome, ordem)
      JOIN mapcartctrl.t_qua_medidadequalidade m ON m.nome = o.nome
    ON CONFLICT (id_medidadequalidade) DO NOTHING;

    -- CQ de Posição Geográfica de Localidade (proposta da equipe de CQ do DF, 2026-12-02): grade de 2,5 km; omissão na
    -- grade completa, o resto na grade filtrada pelos pontos de localidade.
    INSERT INTO mapcartacomp.atividade (cod_projeto, id_tema, fase, nome, geracao, grade_nivel, id_medidadequalidade,
                                        universo)
    SELECT v_projeto, t.id, 'cq', 'CQ BC100 - Posição Geográfica de Localidade - ' || a.medida, 'amostra_area', 2500,
           m.id, a.universo
      FROM (VALUES ('Comissão', 'grade_filtrada'), ('Omissão', 'grade_completa'),
                   ('Acurácia Posicional', 'grade_filtrada'), ('Acurácia Temática', 'grade_filtrada')) a (medida, universo)
      JOIN mapcartctrl.t_qua_medidadequalidade m ON m.nome = a.medida
      JOIN mapcartacomp.tema t ON t.nome = 'Posição Geográfica de Localidade'
    ON CONFLICT (cod_projeto, nome) DO NOTHING;

    -- CQ de ADE na grade de 2,5 km, a da aquisição; comissão e consistência topológica nas células com ADE (como o DF
    -- já sorteava, oficina de 2026-09-29).
    UPDATE mapcartacomp.atividade a SET grade_nivel = 2500
      FROM mapcartacomp.tema t
     WHERE t.id = a.id_tema AND t.nome = 'Área Densamente Edificada' AND a.fase = 'cq' AND a.cod_projeto = v_projeto
       AND a.grade_nivel IS DISTINCT FROM 2500;
    UPDATE mapcartacomp.atividade a SET universo = 'grade_filtrada'
     WHERE a.cod_projeto = v_projeto AND a.universo <> 'grade_filtrada'
       AND a.nome IN ('CQ BC100 - Área Densamente Edificada - Comissão',
                      'CQ BC100 - Área Densamente Edificada - Consistência Topológica');

    -- Camadas das atividades novas.
    INSERT INTO mapcartacomp.atividade_camada (id_atividade, camada)
    SELECT a.id, 'lml_posic_geo_localidade_p'
      FROM mapcartacomp.atividade a JOIN mapcartacomp.tema t ON t.id = a.id_tema
     WHERE t.nome = 'Posição Geográfica de Localidade' AND a.cod_projeto = v_projeto
    ON CONFLICT DO NOTHING;
END
$$;
