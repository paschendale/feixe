"""D3c e D5: regras da barra do Feixe para o CQ e a correção de inspeção, sem o QGIS: que ações aparecem, a barra de
status e as mensagens que levam a pessoa ao próximo passo (D-136)."""

from feixe.ui import regras


def test_acoes_do_avaliador_so_com_amostras_e_ciente_so_com_ocorrencia():
    assert regras.acoes_visiveis({}) == {
        "proxima_amostra": False, "conforme": False, "nao_conforme": False, "ocorrencia": False, "ciente": False,
        "proxima_ocorrencia": False, "tratada": False, "proxima": False, "pular": False, "concluir": False,
        "desfazer": False,
    }  # fmt: skip
    avaliador = regras.acoes_visiveis({"amostras": 20, "pendentes": 0, "ciencia": 0}, "cq")
    assert all(avaliador[a] for a in regras.ACOES_AVALIADOR) and not avaliador["ciente"]
    # D-148: a barra de avaliação só no modo Avaliar (o grupo Controle de qualidade ligado).
    for modo in (None, "execucao", "supervisao"):
        fora = regras.acoes_visiveis({"amostras": 20}, modo)
        assert not any(fora[a] for a in regras.ACOES_AVALIADOR)
    apm = regras.acoes_visiveis({"amostras": 0, "pendentes": 0, "ciencia": 2}, "execucao")
    assert apm["ciente"] and not any(apm[a] for a in regras.ACOES_AVALIADOR)
    assert regras.acoes_visiveis(None)["ciente"] is False


def test_barra_da_execucao_so_no_modo_executar():
    # D-150: próxima, pular e concluir e as da correção só com o grupo Execução ligado; sem o grupo, nada.
    cheio = {"amostras": 20, "ciencia": 2, "correcao": 3}
    exe = regras.acoes_visiveis(cheio, "execucao")
    assert all(exe[a] for a in (*regras.ACOES_EXECUCAO, "ciente", *regras.ACOES_CORRECAO))
    assert not any(exe[a] for a in regras.ACOES_AVALIADOR)
    for modo in (None, "cq", "supervisao"):
        vis = regras.acoes_visiveis(cheio, modo)
        assert not any(vis[a] for a in (*regras.ACOES_EXECUCAO, *regras.ACOES_CORRECAO)), modo
    assert [a for a, v in regras.acoes_visiveis(cheio, None).items() if v] == ["ciente"]


def test_ciente_em_qualquer_modo():
    """D-208: quem está avaliando, supervisionando ou noutra atividade dá ciência sem trocar de modo; sem ocorrência
    à espera, o Ciente não aparece em modo nenhum."""
    for modo in (None, "execucao", "cq", "supervisao"):
        assert regras.acoes_visiveis({"ciencia": 1}, modo)["ciente"], modo
        assert not regras.acoes_visiveis({"ciencia": 0}, modo)["ciente"], modo


def test_texto_da_barra_de_status():
    p = {"folha_revisao": "2534-1", "concluidas": 7, "total": 20}
    assert regras.texto_status(p, cq=True) == "Feixe · CQ 2534-1 · 7/20 amostras"
    assert regras.texto_status(p) == "Feixe · 2534-1 · 7/20"
    assert regras.texto_status(None, cq=True) == "Feixe"


def _avaliada(status, proxima):
    return {
        "amostra": {"status": status, "elemento": "Omissão", "folha_revisao": "2534-1"},
        "progresso": {"folha_revisao": "2534-1", "concluidas": 8, "total": 20},
        "proxima": proxima,
    }


def test_avaliar_leva_a_proxima_e_a_ultima_diz_o_que_vem_depois():
    prox = {"carga": {"id": 2}, "amostra": {"elemento": "Comissão", "folha_revisao": "2534-1"}}
    assert regras.mensagem_avaliada(_avaliada(0, prox)) == (
        "Amostra não conforme · Omissão · 2534-1 8/20. Próxima: Comissão em 2534-1."
    )
    fim = regras.mensagem_avaliada(_avaliada(1, None))
    assert fim.startswith("Amostra conforme · Omissão · 2534-1 8/20. ") and "supervisor" in fim


def test_mensagem_de_ocorrencia_lembra_a_decisao_so_com_a_amostra_pendente():
    o = {"elemento": "Omissão", "folha_revisao": "2534-1"}
    pend = regras.mensagem_ocorrencia({"ocorrencia": o, "amostra": {"status": None}})
    assert pend == (
        "Ocorrência registrada · Omissão · 2534-1. Ao terminar esta amostra, marque Conforme ou Não conforme."
    )
    assert regras.mensagem_ocorrencia({"ocorrencia": o, "amostra": {"status": 0}}) == (
        "Ocorrência registrada · Omissão · 2534-1."
    )


def test_mensagem_de_ciente_diz_quantas_faltam():
    o = {"elemento": "Omissão", "folha_revisao": "2534-1"}
    assert regras.mensagem_ciente(o, 1) == "Ciente · Omissão · 2534-1. Falta 1 para dar ciência."
    assert regras.mensagem_ciente(o, 3).endswith("Faltam 3 para dar ciência.")
    assert regras.mensagem_ciente(o, 0).endswith("Não há mais ocorrências esperando a sua ciência.")


def test_correcao_so_para_quem_esta_com_folha_na_correcao():
    vis = regras.acoes_visiveis({"amostras": 0, "ciencia": 0, "correcao": 40, "correcao_pendentes": 0}, "execucao")
    # Com tudo tratado as ações continuam: desmarcar vale enquanto a etapa está aberta.
    assert all(vis[a] for a in regras.ACOES_CORRECAO) and not vis["ciente"] and not vis["conforme"]
    assert not any(regras.acoes_visiveis({"correcao": 0})[a] for a in regras.ACOES_CORRECAO)


def test_texto_da_barra_de_status_na_correcao():
    p = {"folha_revisao": "2534-3", "tratadas": 12, "total": 40, "pendentes": 28}
    assert regras.texto_status(p) == "Feixe · Correção 2534-3 · 12/40 tratadas"


def _tratada(tratadas, total, proxima, tratado=True, fila=None):
    return {
        "ocorrencia": {"tratado": tratado, "elemento": "Omissão", "folha_revisao": "2534-1"},
        "progresso": {"folha_revisao": "2534-3", "tratadas": tratadas, "total": total,
                      "pendentes": total - tratadas},
        "proxima": proxima, "fila": fila,
    }  # fmt: skip


def test_tratada_leva_a_proxima_e_a_ultima_diz_que_o_supervisor_decide():
    prox = {"elemento": "Comissão", "folha_revisao": "2534-2"}
    assert regras.mensagem_tratada(_tratada(12, 40, prox)) == (
        "Tratada · Omissão · 2534-3 12/40. Próxima: Comissão em 2534-2."
    )
    fim = regras.mensagem_tratada(_tratada(40, 40, None))
    assert fim.startswith("Tratada · Omissão · 2534-3 40/40. ") and "supervisor" in fim and "Esperando" in fim
    desfeita = regras.mensagem_tratada(_tratada(39, 40, prox, tratado=False))
    assert desfeita.startswith("Tratamento desfeito · Omissão · 2534-3 39/40.")
    fila = regras.mensagem_tratada(_tratada(40, 40, None, fila={"folha_revisao": "2601-1", "atribuidas": 30}))
    assert "O próximo lote da sua fila é o 2601-1 (30 cargas)" in fila


def test_textos_da_atividade_ativa():
    """D-195: o botão de texto da barra e o seletor de atividade."""
    nome = "Aquisição BC100 - Hidrografia"
    assert regras.texto_atividade(None) == ""
    assert regras.texto_atividade(nome, {"folha_revisao": "2534-3", "concluidas": 12, "total": 40}) == (
        "Aquisição BC100 - Hidrografia · 2534-3 · 12/40"
    )
    assert regras.texto_atividade(nome, None, {"cargas": 37, "ocorrencias": 0}) == f"{nome} · 37 cargas"
    assert regras.texto_atividade(nome, None, {}) == f"{nome} · nada pendente"
    correcao = {"folha_revisao": "2534-3", "tratadas": 5, "total": 9}
    assert regras.texto_atividade("Correção · Hidrografia", correcao).endswith("2534-3 · 5/9 tratadas")
    longo = regras.texto_atividade("Revisão pontual BC100 - Hidrografia - corte de massa d'água", None, {})
    assert longo.startswith("Revisão pontual BC100 - Hidrografia - corte de…")
    assert regras.texto_pendentes({"cargas": 1, "ocorrencias": 12}) == "1 carga e 12 ocorrências"
    assert regras.item_atividade(nome, {"cargas": 3}) == f"{nome} — 3 cargas"
    outras = [{"rotulo": "ADE", "pendentes": {"cargas": 4, "total": 4}}, {"rotulo": "LML", "pendentes": {"total": 0}}]
    msg = regras.mensagem_fim_da_atividade(nome, outras)
    assert msg.startswith(f"Acabaram as suas cargas em {nome}.") and "ADE (4 cargas)" in msg and "LML" not in msg
    assert regras.mensagem_fim_da_atividade(nome, []) == f"Acabaram as suas cargas em {nome}."


def test_textos_do_elemento_ativo():
    """D-196: no modo Avaliar, o botão mostra o elemento e o andamento dele em amostras."""
    nome = "CQ · Hidrografia · Omissão"
    p = {"folha_revisao": "2534-1", "concluidas": 7, "total": 20, "amostras": True}
    assert regras.texto_atividade(nome, p) == "CQ · Hidrografia · Omissão · 2534-1 · 7/20 amostras"
    assert regras.texto_atividade(nome, None, {"amostras": 1}) == f"{nome} · 1 amostra"
    outros = [{"rotulo": "CQ · Hidrografia · Comissão", "pendentes": {"amostras": 3, "total": 3}}]
    msg = regras.mensagem_fim_da_atividade(nome, outros, amostras=True)
    assert msg.startswith(f"Acabaram as suas amostras em {nome}.") and "Comissão (3 amostras)" in msg


def test_mensagem_das_camadas_montadas():
    """Sem contar feições (D-197): o modo pedido pela seta, ou os modos montados pelo clique."""
    assert regras.texto_camadas(["execucao", "cq"], "cq") == "Camadas do Feixe carregadas: Controle de qualidade."
    assert regras.texto_camadas(["execucao"]) == "Camadas do Feixe carregadas: Execução."
    assert (
        regras.texto_camadas(["execucao", "cq", "supervisao"])
        == "Camadas do Feixe carregadas: Execução, Controle de qualidade e Supervisão."
    )


def test_execucao_desabilitada_quando_acaba():
    """D-207: Próxima, Pular e Concluir só com carga pendente na atividade ativa; o botão da atividade só com algo
    pendente em alguma atividade da Execução."""

    def sub(chave, cargas=0, ocorrencias=0):
        return {"chave": chave, "pendentes": {"cargas": cargas, "ocorrencias": ocorrencias,
                                              "total": cargas + ocorrencias}}  # fmt: skip

    hid, ade, cor = sub("a-1", 3), sub("a-2"), sub("a-3", ocorrencias=2)
    assert regras.execucao_habilitada(hid, [hid, ade]) == {"cargas": True, "atividade": True}
    # acabou a ativa, há trabalho em outra: a Próxima desliga, o botão fica para trocar
    assert regras.execucao_habilitada(ade, [hid, ade]) == {"cargas": False, "atividade": True}
    # na correção só com ocorrências: Próxima carga não tem o que achar, Próxima ocorrência segue
    assert regras.execucao_habilitada(cor, [ade, cor]) == {"cargas": False, "atividade": True}
    # terminou tudo
    assert regras.execucao_habilitada(ade, [ade, sub("a-4")]) == {"cargas": False, "atividade": False}
    # chegou carga (sincronização, redistribuição, desfazer): religa
    assert regras.execucao_habilitada(sub("a-2", 1), [sub("a-2", 1)]) == {"cargas": True, "atividade": True}
    # sem subgrupo de atividade, a Próxima anda entre todas as cargas do workspace
    assert regras.execucao_habilitada(None, [], 0) == {"cargas": False, "atividade": True}
    assert regras.execucao_habilitada(None, [], 5) == {"cargas": True, "atividade": True}


def test_proxima_atividade_quando_a_ativa_acaba():
    """D-213: terminou a ativa, o Feixe leva à primeira outra com trabalho, na ordem dos subgrupos; quem ainda tem
    trabalho onde está não sai de lá; sem trabalho em nenhuma, não há troca (a barra esmaece, D-207)."""

    def sub(chave, rotulo, cargas=0, ocorrencias=0, correcao=False):
        return {"chave": chave, "rotulo": rotulo, "correcao": correcao,
                "pendentes": {"cargas": cargas, "ocorrencias": ocorrencias, "total": cargas + ocorrencias}}  # fmt: skip

    hid, ade, lml = sub("a-1", "Hidrografia"), sub("a-2", "ADE", 12), sub("a-3", "LML", 30)
    assert regras.atividade_para_redirecionar(hid, [hid, ade, lml]) is ade  # a ordem do seletor, não a maior
    assert regras.atividade_para_redirecionar(lml, [hid, ade, lml]) is None  # a ativa ainda tem trabalho
    assert regras.atividade_para_redirecionar(hid, [hid, sub("a-2", "ADE")]) is None  # acabou tudo
    cor = sub("c-1", "Correção · Hidrografia", ocorrencias=4, correcao=True)
    assert regras.atividade_para_redirecionar(hid, [hid, cor]) is cor  # ocorrências por tratar também são trabalho
    assert regras.atividade_para_redirecionar(None, [ade]) is ade  # não havia ativa: chegou trabalho
    assert regras.proxima_atividade("a-2", [hid, ade, lml]) is lml

    t = regras.texto_troca_de_atividade("Hidrografia", ade)
    assert t["titulo"] == "Atividade terminada" and t["botao"] == "Ir para ADE"
    assert "Você terminou Hidrografia." in t["texto"] and "<b>ADE (12 cargas)</b>" in t["texto"]
    t = regras.texto_troca_de_atividade(None, cor)
    assert t["titulo"] == "Trabalho novo" and "Correção · Hidrografia (4 ocorrências)" in t["texto"]
    longo = sub("a-9", "Aquisição BC100 - Hidrografia - Revisão pontual de drenagem", 1)
    assert len(regras.texto_troca_de_atividade("x", longo)["botao"]) <= len("Ir para ") + 40


def test_atividade_nova_da_sincronizacao_pede_montagem():
    """D-213: a sincronização trouxe carga numa atividade sem subgrupo na Execução (o CQ fica no Avaliar)."""
    grupos = [{"chave": "a-1", "fase": "aquisicao"}, {"chave": "cq-7", "fase": "cq"}]
    assert not regras.ha_atividade_nova(["a-1"], grupos)
    assert regras.ha_atividade_nova(["a-1"], [*grupos, {"chave": "a-2", "fase": "revisao"}])
    assert regras.ha_atividade_nova([], [{"chave": "a-2", "fase": "aquisicao"}])  # Execução sem subgrupo até agora
    assert not regras.ha_atividade_nova(["a-1"], [])


def test_titulo_atualizar_so_cita_versao_quando_ha_uma_mais_nova():
    # Em dia, o manifesto traz a própria versão instalada: o nome não cita versão (antes mostrava a mesma instalada).
    assert regras.titulo_atualizar("em_dia", "0.1.0-rc.10") == "Atualizar o Feixe"
    assert regras.titulo_atualizar("desconhecido", None) == "Atualizar o Feixe"
    assert regras.titulo_atualizar("disponivel", "0.1.0-rc.11") == "Atualizar o Feixe para a 0.1.0-rc.11"
    assert regras.titulo_atualizar("obrigatoria", "0.1.0-rc.11") == "Atualizar o Feixe para a 0.1.0-rc.11"
