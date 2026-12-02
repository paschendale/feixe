-- 010: célula da grade estatística entra no lote quando tem área em comum com ele, e não mais pelo centroide (D-188).
-- A folha 1:100.000 é um retângulo em lat/long e a grade é Albers: na borda sobram células que cobrem parte da folha
-- com o centroide fora, e pelo centroide elas iam só para o lote vizinho (que pode não estar no projeto, estar em
-- outra etapa ou nem ter sido planejado). Agora toda célula com qualquer lasca de área no lote entra; a que só encosta
-- na linha da borda (sem área) fica fora. A célula da borda fica nos dois (até quatro) lotes vizinhos: é melhor
-- fazê-la duas vezes do que deixar a faixa sem ninguém. O índice único das cargas já é por passagem, atividade e
-- geocódigo, então isso é permitido.
-- Compatível com PostgreSQL 9.6. Idempotente.

-- Células do nível com área em comum com o polígono (4674). A célula fica inteira, sem corte na borda.
CREATE OR REPLACE FUNCTION mapcartacomp.f_grade_celulas(p_geom geometry, p_nivel integer)
RETURNS TABLE (geocodigo text, geom geometry)
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_geom geometry;
    v_ext geometry;
    v_i0 bigint;
    v_i1 bigint;
    v_j0 bigint;
    v_j1 bigint;
BEGIN
    IF (SELECT descritor FROM mapcartacomp.f_grade_descritor(p_nivel)) IS NULL THEN
        RAISE EXCEPTION 'nível da grade estatística desconhecido: % m', p_nivel USING ERRCODE = 'invalid_parameter_value';
    END IF;
    v_geom := ST_SetSRID(p_geom, 4674);
    IF NOT ST_IsValid(v_geom) THEN
        v_geom := ST_MakeValid(v_geom);
    END IF;
    -- Arestas densificadas antes de projetar: um paralelo vira arco na projeção.
    v_ext := ST_Transform(ST_Segmentize(v_geom, 0.01), mapcartacomp.f_grade_proj());
    v_i0 := floor((ST_XMin(v_ext) - 2800000) / p_nivel)::bigint - 1;
    v_i1 := floor((ST_XMax(v_ext) - 2800000) / p_nivel)::bigint + 1;
    v_j0 := floor((ST_YMin(v_ext) - 7350000) / p_nivel)::bigint - 1;
    v_j1 := floor((ST_YMax(v_ext) - 7350000) / p_nivel)::bigint + 1;
    -- As células candidatas (o envelope e uma célula de folga) são projetadas em lote, num ST_Transform só: com a
    -- projeção em string proj4, cada chamada monta a transformação de novo, e uma chamada por célula custa
    -- milissegundos. Fica a célula cujo interior encontra o interior do polígono (DE-9IM: interior x interior de
    -- dimensão 2), ou seja, com área em comum; a que só toca a borda tem interseção de dimensão 0 ou 1.
    RETURN QUERY
    WITH cand AS (
        SELECT row_number() OVER (ORDER BY j, i) AS k, 2800000 + i * p_nivel AS x0, 7350000 + j * p_nivel AS y0
          FROM generate_series(v_j0, v_j1) j, generate_series(v_i0, v_i1) i
    ), celulas AS (
        SELECT (d).path[1] AS k, (d).geom AS celula
          FROM (SELECT ST_Dump(ST_Transform(ST_Collect(ST_MakeEnvelope(x0, y0, x0 + p_nivel, y0 + p_nivel) ORDER BY k),
                                            mapcartacomp.f_grade_proj(), 4674)) AS d
                  FROM cand) s
    )
    SELECT mapcartacomp.f_grade_geocodigo(p_nivel, c.x0, c.y0), ST_Multi(t.celula)
      FROM cand c JOIN celulas t ON t.k = c.k
     WHERE t.celula && v_geom AND ST_Relate(v_geom, t.celula, '2********')
     ORDER BY c.k;
END
$$;

-- Carga de lote-folha precisa pertencer à folha ------------------------------------------------------------------
-- Recusa INSERT ou UPDATE (da geometria, do geocódigo ou da passagem de etapa) de carga que não pertence à folha:
-- - carga gerada pela grade estatística (com geocódigo): a célula tem que ter área em comum com a folha (D-188). A
--   célula fica inteira e pode passar da borda (D-73), e a da borda pertence às folhas que ela cobre;
-- - carga sem geocódigo (legada ou malha importada): menos da metade da área dentro da folha é recusada (D-51). Pega o
--   erro de lançar cargas no rótulo da folha errada; células que vazam um pouco continuam aceitas.
-- Lotes livres não são verificados. O gatilho é o mesmo da 006; só a função muda.
CREATE OR REPLACE FUNCTION mapcartacomp.f_carga_na_folha() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_folha integer;
    v_nome text;
    v_fracao double precision;
BEGIN
    SELECT l.id_articulacao_scn, l.nome INTO v_folha, v_nome
      FROM mapcartacomp.lote_etapa le JOIN mapcartacomp.lote l ON l.id = le.id_lote
     WHERE le.id = NEW.id_lote_etapa AND l.tipo = 'folha';
    IF v_folha IS NULL THEN
        RETURN NEW;
    END IF;
    IF NEW.geocodigo IS NOT NULL THEN
        IF NOT EXISTS (SELECT 1 FROM mapcartctrl.t_articulacao_scn a
                         CROSS JOIN mapcartacomp.f_grade_celula(NEW.geocodigo) c
                        WHERE a.id_articulacao_scn = v_folha AND a.geom && c
                          AND ST_Relate(a.geom, c, '2********')) THEN
            RAISE EXCEPTION 'carga fora da folha %: a célula % não tem área em comum com ela', v_nome, NEW.geocodigo
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    v_fracao := mapcartacomp.f_fracao_na_folha(NEW.geom, v_folha);
    IF v_fracao < 0.5 THEN
        RAISE EXCEPTION 'carga fora da folha %: só % %% da área está dentro dela', v_nome, round((100 * v_fracao)::numeric, 1)
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

COMMENT ON FUNCTION mapcartacomp.f_grade_centroide(text) IS
    'Centro da célula em SIRGAS2000 (4674). Não decide mais a folha da célula (D-188).';
COMMENT ON COLUMN mapcartacomp.carga_trabalho.geocodigo IS
    'Geocódigo da célula da grade estatística do IBGE (ex.: 5KME5725N9425) quando a carga foi gerada pela grade. '
    'Nulo nas cargas legadas e nas de malha importada. Com geocódigo, a carga pertence a toda folha com que a célula '
    'tem área em comum: a célula da borda fica nas folhas vizinhas (010, D-188).';
COMMENT ON COLUMN mapcartacomp.atividade.universo IS
    'Universo do sorteio do CQ por área: grade_completa (células com área em comum com o lote) ou grade_filtrada (só '
    'as que contêm feições das camadas da atividade, na base cartográfica do projeto e da UF).';
