-- 008: camadas da EDGV trabalhadas em cada atividade (uma atividade, uma ou várias camadas) e nomes do pré-seed do
-- BC100 pelas classes da EDGV 3.0. Compatível com PostgreSQL 9.6. Idempotente.
--
-- O tema é o grupo que a GGC trabalha como unidade (tem fluxo e lotes próprios); as camadas dizem o que a atividade
-- adquire, revisa ou avalia. "LML" era só a posição geográfica de localidade, e o nome local é outro tema, com fluxo
-- próprio. A coluna atividade.camada_alvo (uma camada só) fica sem uso.

CREATE TABLE IF NOT EXISTS mapcartacomp.atividade_camada (
    id_atividade integer NOT NULL REFERENCES mapcartacomp.atividade (id) ON DELETE CASCADE,
    -- Classe da EDGV com o sufixo da geometria, como a tabela no banco de produção: hid_trecho_drenagem_l.
    camada text NOT NULL CHECK (camada ~ '^[a-z]+_[a-z0-9_]+_[apl]$'),
    criado_em timestamptz NOT NULL DEFAULT now(),
    criado_por text NOT NULL DEFAULT CURRENT_USER,
    PRIMARY KEY (id_atividade, camada)
);
COMMENT ON TABLE mapcartacomp.atividade_camada IS
    'Camadas (classes da EDGV, com o sufixo da geometria) trabalhadas pela atividade: uma (lml_nome_local_p) ou um grupo '
    '(as hid_* da hidrografia).';
CREATE INDEX IF NOT EXISTS atividade_camada_camada_idx ON mapcartacomp.atividade_camada (camada);

-- Temas: nomes das classes da EDGV, e o nome local como tema à parte.
UPDATE mapcartacomp.tema SET nome = 'Área Densamente Edificada'
 WHERE nome = 'Áreas densamente edificadas'
   AND NOT EXISTS (SELECT 1 FROM mapcartacomp.tema WHERE nome = 'Área Densamente Edificada');
UPDATE mapcartacomp.tema SET nome = 'Posição Geográfica de Localidade'
 WHERE nome = 'LML'
   AND NOT EXISTS (SELECT 1 FROM mapcartacomp.tema WHERE nome = 'Posição Geográfica de Localidade');
INSERT INTO mapcartacomp.tema (nome) VALUES ('Nome Local') ON CONFLICT (nome) DO NOTHING;

DO $$
DECLARE
    v_projeto integer;
BEGIN
    SELECT cod_projeto INTO v_projeto FROM mapcartctrl.t_projeto WHERE nom_projeto = 'BC100';
    IF v_projeto IS NULL THEN
        RAISE EXCEPTION 'projeto BC100 ausente em mapcartctrl.t_projeto';
    END IF;

    UPDATE mapcartacomp.atividade a
       SET nome = replace(a.nome, 'Áreas densamente edificadas', 'Área Densamente Edificada')
     WHERE a.cod_projeto = v_projeto AND a.nome LIKE '%Áreas densamente edificadas%'
       AND NOT EXISTS (SELECT 1 FROM mapcartacomp.atividade b WHERE b.cod_projeto = v_projeto
                          AND b.nome = replace(a.nome, 'Áreas densamente edificadas', 'Área Densamente Edificada'));
    UPDATE mapcartacomp.atividade a SET nome = 'Aquisição BC100 - Posição Geográfica de Localidade'
     WHERE a.cod_projeto = v_projeto AND a.nome = 'Aquisição BC100 - LML'
       AND NOT EXISTS (SELECT 1 FROM mapcartacomp.atividade b WHERE b.cod_projeto = v_projeto
                          AND b.nome = 'Aquisição BC100 - Posição Geográfica de Localidade');

    -- Nome local: aquisição na grade de 2,5 km, como a posição geográfica de localidade.
    INSERT INTO mapcartacomp.atividade (cod_projeto, id_tema, fase, nome, geracao, grade_nivel)
    SELECT v_projeto, t.id, 'aquisicao', 'Aquisição BC100 - Nome Local', 'grade', 2500
      FROM mapcartacomp.tema t WHERE t.nome = 'Nome Local'
    ON CONFLICT (cod_projeto, nome) DO NOTHING;

    -- Camadas de cada tema do pré-seed, ligadas a todas as atividades do tema no BC100 (aquisição, revisões, CQ...).
    INSERT INTO mapcartacomp.atividade_camada (id_atividade, camada)
    SELECT a.id, c.camada
      FROM (VALUES
        ('Hidrografia', 'hid_area_umida_a'), ('Hidrografia', 'hid_banco_areia_a'), ('Hidrografia', 'hid_banco_areia_l'),
        ('Hidrografia', 'hid_barragem_a'), ('Hidrografia', 'hid_barragem_l'), ('Hidrografia', 'hid_barragem_p'),
        ('Hidrografia', 'hid_canal_vala_a'), ('Hidrografia', 'hid_canal_vala_l'), ('Hidrografia', 'hid_corredeira_a'),
        ('Hidrografia', 'hid_corredeira_l'), ('Hidrografia', 'hid_corredeira_p'), ('Hidrografia', 'hid_dique_a'),
        ('Hidrografia', 'hid_dique_l'), ('Hidrografia', 'hid_dique_p'), ('Hidrografia', 'hid_fonte_dagua_p'),
        ('Hidrografia', 'hid_foz_maritima_a'), ('Hidrografia', 'hid_foz_maritima_l'),
        ('Hidrografia', 'hid_foz_maritima_p'), ('Hidrografia', 'hid_ilha_a'), ('Hidrografia', 'hid_ilha_l'),
        ('Hidrografia', 'hid_ilha_p'), ('Hidrografia', 'hid_massa_dagua_a'), ('Hidrografia', 'hid_quebramar_molhe_a'),
        ('Hidrografia', 'hid_quebramar_molhe_l'), ('Hidrografia', 'hid_queda_dagua_a'),
        ('Hidrografia', 'hid_queda_dagua_l'), ('Hidrografia', 'hid_queda_dagua_p'), ('Hidrografia', 'hid_recife_a'),
        ('Hidrografia', 'hid_recife_l'), ('Hidrografia', 'hid_recife_p'), ('Hidrografia', 'hid_sumidouro_vertedouro_p'),
        ('Hidrografia', 'hid_terreno_sujeito_inundacao_a'), ('Hidrografia', 'hid_trecho_drenagem_l'),
        ('Área Densamente Edificada', 'lml_area_densamente_edificada_a'),
        ('Posição Geográfica de Localidade', 'lml_posic_geo_localidade_p'),
        ('Nome Local', 'lml_nome_local_p')
      ) c (tema, camada)
      JOIN mapcartacomp.tema t ON t.nome = c.tema
      JOIN mapcartacomp.atividade a ON a.id_tema = t.id AND a.cod_projeto = v_projeto
    ON CONFLICT DO NOTHING;
END
$$;

COMMENT ON COLUMN mapcartacomp.atividade.camada_alvo IS 'Sem uso desde a 008: as camadas ficam em atividade_camada.';

