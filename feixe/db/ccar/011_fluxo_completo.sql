-- 011: fluxo completo de ADE, posição geográfica de localidade e nome local (D-190): correção de inspeção e envio à
-- GCQ nos três; correção topológica só na ADE (os outros dois são pontos). Compatível com PostgreSQL 9.6. Idempotente.

DO $$
DECLARE
    v_projeto integer;
BEGIN
    SELECT cod_projeto INTO v_projeto FROM mapcartctrl.t_projeto WHERE nom_projeto = 'BC100';
    IF v_projeto IS NULL THEN
        RAISE EXCEPTION 'projeto BC100 ausente em mapcartctrl.t_projeto';
    END IF;

    INSERT INTO mapcartacomp.atividade (cod_projeto, id_tema, fase, nome, geracao)
    SELECT v_projeto, t.id, a.fase, a.nome, a.geracao
      FROM (VALUES
        ('Área Densamente Edificada', 'correcao_inspecao', 'Correção de inspeção BC100 - Área Densamente Edificada',
         'manual'),
        ('Área Densamente Edificada', 'correcao_topologica', 'Correção topológica BC100 - Área Densamente Edificada',
         'manual'),
        ('Área Densamente Edificada', 'envio_gcq', 'Envio à GCQ BC100 - Área Densamente Edificada', 'nenhuma'),
        ('Posição Geográfica de Localidade', 'correcao_inspecao',
         'Correção de inspeção BC100 - Posição Geográfica de Localidade', 'manual'),
        ('Posição Geográfica de Localidade', 'envio_gcq', 'Envio à GCQ BC100 - Posição Geográfica de Localidade',
         'nenhuma'),
        ('Nome Local', 'correcao_inspecao', 'Correção de inspeção BC100 - Nome Local', 'manual'),
        ('Nome Local', 'envio_gcq', 'Envio à GCQ BC100 - Nome Local', 'nenhuma')
      ) a (tema, fase, nome, geracao)
      JOIN mapcartacomp.tema t ON t.nome = a.tema
    ON CONFLICT (cod_projeto, nome) DO NOTHING;

    -- Camadas do tema nas atividades novas, como nas outras do tema (008).
    INSERT INTO mapcartacomp.atividade_camada (id_atividade, camada)
    SELECT a.id, c.camada
      FROM mapcartacomp.atividade a
      JOIN (VALUES ('Área Densamente Edificada', 'lml_area_densamente_edificada_a'),
                   ('Posição Geográfica de Localidade', 'lml_posic_geo_localidade_p'),
                   ('Nome Local', 'lml_nome_local_p')) c (tema, camada)
        ON true
      JOIN mapcartacomp.tema t ON t.id = a.id_tema AND t.nome = c.tema
     WHERE a.cod_projeto = v_projeto AND a.fase IN ('correcao_inspecao', 'correcao_topologica', 'envio_gcq')
    ON CONFLICT DO NOTHING;
END
$$;
