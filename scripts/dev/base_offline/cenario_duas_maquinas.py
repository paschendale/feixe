#!/usr/bin/env python3
"""Cenário Duas máquinas: a pasta do trabalho do Levar trabalho levada de um computador a outro e devolvida.

A mesma pessoa (perfil V, que inclui o O) tem cargas da aquisição de Nome Local na folha 2530 (lote 1647, atividade
16) e uma amostra de CQ da Hidrografia na mesma folha (lote 1547, etapa 112). Cada "computador" é uma `Maquina`: uma
raiz ~/.feixe própria (no temporário) e a conta configurada no Feixe dele.

1. Rodada 1. Máquina A (a conta da pessoa configurada): o projeto dela tem a camada da base, um insumo de arquivo
   dentro da pasta do projeto e outro fora. Levar trabalho salva a pasta do trabalho no "pendrive"; a pasta é copiada
   para a máquina B (sem conta configurada) e guardada também como cópia velha. Em B, a pessoa abre o projeto da
   pasta: workspace e conta do pacote, sem senha; conclui uma carga, registra uma ocorrência na amostra de CQ e edita
   a base (nova, alterada, apagada). Enquanto isso, em A, ela trabalha online em outra carga (nada travado). B devolve
   com a senha da conta do pacote: a base é gravada uma vez, as cargas e a ocorrência chegam, a marca de devolvido
   fica no sync_log e as feições levam a conta do pacote. A cópia velha da pasta, aberta e devolvida, é recusada e o
   banco não muda.
2. Rodada 2. A leva de novo; a pasta vai para a máquina B2, com OUTRA conta configurada: abre com a conta do pacote
   sem mexer na de B2; a pessoa conclui uma carga e altera uma feição. A pasta volta para A, que devolve (a conta
   configurada é a do pacote: nada pede senha).

Contas escolhidas em tempo de execução (as do índice 0, as mesmas do Nome Local: não rode os dois ao mesmo tempo).
Arquivos só no temporário. No fim, tudo desfeito e conferido.

Uso: /Applications/QGIS-LTR.app/Contents/MacOS/bin/python3 scripts/dev/base_offline/cenario_duas_maquinas.py
"""

from __future__ import annotations

import os
import shutil
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from scripts.dev.base_offline import comum as c  # noqa: E402

CENARIO = "duas_maquinas"
INDICE = 0  # as contas do índice 0 (as do Nome Local)
LOTE, LOTE_CQ = 1647, 1547  # folha 2530: Nome Local (fluxo 32) e Hidrografia (fluxo 29)
ETAPA_AQ, ETAPA_CQ = 127, 112
ATV_AQ = 16
ESQUEMA, TABELA = "bc100ggcdf_base", "lml_nome_local_p"
B_ALTERA, B_APAGA, A_ONLINE, B2_ALTERA = 3218, 3220, 3216, 3219  # nomes locais, cada um numa célula da pessoa
NOVA = "Duas máquinas · nome novo"
MARCA_B, MARCA_B2 = " (máquina B)", " (máquina B2)"


def _insumo(caminho: str, nome: str) -> None:
    """Um GeoPackage de pontos (dados inventados) para o insumo de arquivo do projeto."""
    from qgis.core import (
        QgsFeature,
        QgsGeometry,
        QgsPointXY,
        QgsProject,
        QgsVectorFileWriter,
        QgsVectorLayer,
    )

    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    mem = QgsVectorLayer("Point?crs=EPSG:4674&field=nome:string(20)", nome, "memory")
    f = QgsFeature(mem.fields())
    f.setAttribute("nome", "apoio")
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(-46.17, -19.70)))
    mem.dataProvider().addFeatures([f])
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName = "GPKG", nome
    gravar = getattr(QgsVectorFileWriter, "writeAsVectorFormatV3", None) or QgsVectorFileWriter.writeAsVectorFormatV2
    erro = gravar(mem, caminho, QgsProject.instance().transformContext(), o)
    assert erro[0] == QgsVectorFileWriter.NoError, erro


def _dentro(camada, pasta: str) -> bool:
    return os.path.realpath(camada.source().split("|")[0]).startswith(os.path.realpath(pasta) + os.sep)


def _retrato(le: int, le_cq: int) -> dict:
    """O que um envio poderia mudar no banco: a base, as cargas e amostras da pessoa, as ocorrências e as marcas."""
    return {
        "base": {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)},
        "cargas": c.consultar_admin(
            f"SELECT id, concluido, responsavel FROM {c.S}.carga_trabalho WHERE id_lote_etapa = ANY(%s) ORDER BY id",
            ([le, le_cq],),
        ),  # fmt: skip
        "ocorrencias": c.consultar_admin(
            f"SELECT uuid::text FROM {c.S}.cq_inspecao WHERE id_lote_etapa = %s ORDER BY 1", (le_cq,)
        ),  # fmt: skip
        "marcas": c.consultar_admin(
            f"SELECT uuid::text, detalhe::text FROM {c.S}.sync_log WHERE tabela = 'pacote_offline' ORDER BY id"
        ),  # fmt: skip
    }


def _marca(uid: str):
    return c.consultar_admin(f"SELECT usuario, detalhe FROM {c.S}.sync_log WHERE tabela = 'pacote_offline' "
                             "AND uuid = %s::uuid", (uid,))  # fmt: skip


def rodar():
    bat = c.Bateria(CENARIO, indice=INDICE)
    res = bat.res
    sup = bat.supervisor()
    if not bat.avaliadores or not bat.operadores:
        res.add("-", "-", "contas de teste", c.FALHA,
                f"precisa de 1 conta V e 1 O; tem {len(bat.avaliadores)} e {len(bat.operadores)}")  # fmt: skip
        res.salvar()
        return res.linhas
    p = bat.pessoa(bat.avaliadores[0])  # "Pessoa 1"
    outra = bat.operadores[0]
    bat.anon.registrar(outra, "Pessoa 2")
    senha = c._senha_teste()
    A = c.Maquina("A", conta=p.conta, senha=senha)
    B = c.Maquina("B")  # sem conta configurada
    B2 = c.Maquina("B2", conta=outra, senha=senha)
    lim = bat.limpeza([LOTE, LOTE_CQ], tabelas_base=[(ESQUEMA, TABELA, "")])
    pend = c.migracoes_pendentes()
    res.add(
        "-",
        "-",
        "migrações do Feixe no dev",
        c.OK if not pend else c.BLOQUEADO,
        "o dev tem todas as migrações de feixe/db/ccar" if not pend else f"bloqueado: o dev não tem {pend}",
    )
    res.add("-", "-", "kit ccar no dev", c.OK if c.ccar_aplicado() else c.BLOQUEADO,
            "a view mapcartctrl.v_edgv_categoria_classe existe" if c.ccar_aplicado() else
            "bloqueado: ccar (a view não existe; as edições na base vão falhar)")  # fmt: skip
    try:
        st = _preparar(bat, sup, p)
        if st:
            _rodada1(bat, sup, p, A, B, st)
            _rodada2(bat, sup, p, A, B2, st)
    except Exception as e:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        res.add("-", "-", "cenário interrompido", c.FALHA, f"{type(e).__name__}: {e}")
    finally:
        bat.encerrar()
    _ = lim
    return res.linhas


# --- supervisor -------------------------------------------------------------------------------------------------------
def _preparar(bat, sup, p):
    res = bat.res
    st = {}
    with res.passo(
        ATV_AQ, "grade + amostra de CQ", "supervisor: cargas da aquisição e uma amostra de CQ para a pessoa"
    ) as r:
        sup.concluir_aberta(LOTE, "bateria: conclui a passagem aberta para abrir outra")
        le = sup.nova_passagem(LOTE, ETAPA_AQ, "bateria: duas máquinas")
        sup.preparar(le)
        dono = sup.cargas_com_feicoes(le, ESQUEMA, TABELA, [B_ALTERA, B_APAGA, A_ONLINE, B2_ALTERA])
        assert len(set(dono.values())) == 4, dono
        ra = sup.atribuir(p.conta, ids=list(dono.values()))
        sup.concluir_aberta(LOTE_CQ, "bateria: conclui a passagem aberta para abrir o CQ")
        le_cq = sup.nova_passagem(LOTE_CQ, ETAPA_CQ, "bateria: duas máquinas, CQ")
        sup.preparar(le_cq)
        am = sup.amostras(le_cq)
        assert am, "o CQ não gerou amostras"
        rc = sup.atribuir(p.conta, ids=[am[0]["id"]])
        assert ra["atribuidas"] == 4 and rc["atribuidas"] == 1, (ra, rc)
        st = {"le": le, "le_cq": le_cq, "dono": dono, "amostra": am[0]}
        r["detalhe"] = (f"Pessoa 1: 4 células da aquisição de Nome Local (passagem {le}) e 1 amostra de CQ da "
                        f"Hidrografia (passagem {le_cq}, atividade {am[0]['id_atividade']})")  # fmt: skip
    return st if r["ok"] is True else None


def _abrir_em_a(p, A):
    """A pessoa no computador A: sincroniza, monta o grupo Feixe e escolhe Executar · Nome Local."""
    r = p.entrar(maquina=A).sincronizar()
    assert r.get("estado") == "ok", r
    p.montar()
    ativa = p.modo_execucao(ATV_AQ)
    assert ativa and ATV_AQ in ativa["atividades"], ativa
    return ativa


def _abrir_pasta(p, maquina, copia, prefixo):
    """A pessoa no computador `maquina` abre o projeto de dentro da pasta (como o readProject faria)."""
    from qgis.core import QgsProject

    p.entrar(maquina=maquina)
    assert QgsProject.instance().read(copia), QgsProject.instance().error()
    return p.projeto_aberto(prefixo)


# --- rodada 1: A leva, B trabalha e devolve, cópia velha recusada -----------------------------------------------------
def _rodada1(bat, sup, p, A, B, st):
    from feixe.base_offline import portatil
    from feixe.core import config
    from feixe.core.dados.local import cargas as lc
    from feixe.core.dados.local import cq as lcq
    from qgis.core import QgsProject, QgsVectorLayer

    res = bat.res
    M = "pasta do trabalho"
    senha = c._senha_teste()
    p.projeto_arquivo = os.path.join(A.disco, "trabalho", "Meu Projeto", "Meu Projeto.qgz")  # no disco de A
    proj_dir = os.path.dirname(p.projeto_arquivo)
    dentro = os.path.join(proj_dir, "insumos", "apoio campo.gpkg")
    fora = os.path.join(A.disco, "apoio (geral)", "limites.gpkg")

    with res.passo(ATV_AQ, M, "A: projeto com a base, um insumo dentro da pasta do projeto e outro fora") as r:
        _abrir_em_a(p, A)
        p.projeto_base([(ESQUEMA, TABELA)], salvar=False)
        _insumo(dentro, "apoio")
        _insumo(fora, "limites")
        for caminho, camada_gpkg, nome in ((dentro, "apoio", "Apoio de campo"), (fora, "limites", "Limites")):
            camada = QgsVectorLayer(f"{caminho}|layername={camada_gpkg}", nome, "ogr")
            assert camada.isValid(), nome
            QgsProject.instance().addMapLayer(camada)
        p.salvar_projeto()
        r["detalhe"] = "camada da base + 'Apoio de campo' (dentro) + 'Limites' (fora da pasta do projeto)"
    if r["ok"] is not True:
        return

    with res.passo(ATV_AQ, M, "A: Levar trabalho salva a pasta do trabalho no pendrive") as r:
        pendrive = p.pendrive()
        s = p.trabalhar_offline("01-A-levar", destino=pendrive)
        assert s.pasta and s.gpkg, (s.mensagens, s.erro, s.perguntas)
        pasta = s.pasta
        dados = portatil.ler(pasta)
        cam = portatil.caminhos(pasta)
        copia = os.path.join(pasta, dados["arquivo"])
        # Pendrive vazio: a pasta do trabalho é ele mesmo; com algo dentro, uma pasta nova dentro dele.
        assert os.path.realpath(pendrive) in (os.path.realpath(pasta), os.path.dirname(os.path.realpath(pasta))), pasta
        assert dados["conta"] == p.conta and dados["estado"] == "offline", dados
        assert os.path.isfile(cam.workspace) and os.path.isfile(cam.base) and os.path.isfile(copia)
        assert os.path.isfile(os.path.join(pasta, "insumos", "apoio campo.gpkg")), "o insumo de dentro não foi"
        externos = [os.path.join(d, f) for d, _s, fs in os.walk(os.path.join(pasta, "externos")) for f in fs]
        assert any(f.endswith("limites.gpkg") for f in externos), externos
        assert QgsProject.instance().fileName() == copia and p.camada(TABELA).providerType() == "ogr"
        st.update(pasta=pasta, copia_nome=dados["arquivo"], uid=dados["uuid"])
        r["captura"] = s.vistos[0]["captura"] if s.vistos else None
        r["detalhe"] = (f"pasta {os.path.basename(pasta)} no pendrive; pacote {dados['uuid'][:8]}…, conta da Pessoa "
                        f"1; insumos: o de dentro na mesma estrutura, o de fora em externos/; mensagem: "
                        f"{s.mensagens[-1] if s.mensagens else '-'}")  # fmt: skip
    if r["ok"] is not True:
        return

    with res.passo(
        ATV_AQ, M, "A fecha o projeto: a conta e o workspace de A voltam; a pasta vai para B e é copiada"
    ) as r:
        QgsProject.instance().clear()
        assert p.p.pacote_ativo() is None, "o pacote continuou valendo em A"
        assert os.path.realpath(p.ws.caminho).startswith(os.path.realpath(A.raiz)), p.ws.caminho
        nome = os.path.basename(st["pasta"])
        st["pasta_b"] = os.path.join(B.disco, "E", nome)
        st["velha"] = os.path.join(c.TEMP, "copia-velha", nome)
        shutil.copytree(st["pasta"], st["pasta_b"])
        shutil.copytree(st["pasta"], st["velha"])
        r["detalhe"] = "pasta copiada para o disco de B e guardada uma cópia velha; o workspace de A segue em A"

    copia_b = os.path.join(st["pasta_b"], st["copia_nome"])
    with res.passo(ATV_AQ, M, "B (sem conta configurada) abre o projeto da pasta: workspace e conta do pacote") as r:
        s = _abrir_pasta(p, B, copia_b, "02-B-abrir")
        cam = portatil.caminhos(st["pasta_b"])
        assert config.credenciais(bat.amb) is None, "B ganhou uma conta configurada"
        assert p.p.conta_efetiva() == p.conta and p.p.credenciais_efetivas() is None, "pediu senha offline"
        assert os.path.realpath(p.ws.caminho) == os.path.realpath(cam.workspace), p.ws.caminho
        for nome in ("Apoio de campo", "Limites"):
            camada = p.camada(nome)
            assert camada.isValid() and _dentro(camada, st["pasta_b"]), (nome, camada.source())
        assert p.camada(TABELA).providerType() == "ogr" and _dentro(p.camada(TABELA), st["pasta_b"])
        with p.ws.leitura() as ex:
            minhas = [lc.uma(ex, i) for i in st["dono"].values()]
            n_cargas = ex.um("SELECT count(*) AS n FROM carga_trabalho")["n"]
        assert all(x and x["responsavel"] == p.conta for x in minhas), minhas
        aviso = next((m for m in s.mensagens if "Trabalho levado pelo usuário" in m), None)
        assert aviso, s.mensagens
        assert not os.path.exists(os.path.join(B.raiz, "dev")), "B ganhou um workspace em ~/.feixe"
        r["captura"] = c.capturar_mensagem(aviso, bat.captura("02-B-abrir-aviso.png"), 0, bat.anon)
        r["detalhe"] = f"aviso: {aviso}; workspace da pasta com {n_cargas} cargas; nada pediu senha"
    if r["ok"] is not True:
        return

    with res.passo(ATV_AQ, M, "B offline: conclui uma carga, registra uma ocorrência e edita a base") as r:
        from qgis.core import QgsGeometry, QgsPointXY

        a = st["amostra"]
        with p.ws.transacao() as ex:
            lc.concluir(ex, st["dono"][B_ALTERA])
            o = lcq.registrar(ex, a["x"], a["y"], a["id"], "bateria: ocorrência registrada na máquina B")
        st["ocorrencia"] = o["ocorrencia"]["uuid"]
        lyr = p.camada(TABELA)
        f = next(lyr.getFeatures(f'"id" = {B_ALTERA}'))
        ponto = QgsGeometry.fromPointXY(QgsPointXY(f.geometry().asPoint().x() + 0.003, f.geometry().asPoint().y()))
        st["nome_b"] = f"{f['nome']}{MARCA_B}"
        feito = c.editar(lyr, alterar={B_ALTERA: {"nome": st["nome_b"]}}, criar=[({"nome": NOVA}, ponto)],
                         apagar=[B_APAGA])  # fmt: skip
        n = p.alteracoes()
        with p.ws.leitura() as ex:
            outbox = ex.um("SELECT count(*) AS n FROM outbox")["n"]
        assert n == 3 and outbox >= 2, (n, outbox)
        QgsProject.instance().clear()  # B fecha o QGIS
        r["detalhe"] = f"{feito}; {n} alterações na base; {outbox} itens na outbox da pasta"
    if r["ok"] is not True:
        return

    with res.passo(ATV_AQ, M, "A, ao mesmo tempo, trabalha online em outra carga (nada travado)") as r:
        _abrir_em_a(p, A)
        assert p.p.pacote_ativo() is None
        with p.ws.transacao() as ex:
            lc.concluir(ex, st["dono"][A_ONLINE])
        sinc = p.sincronizar()
        assert sinc.get("estado") == "ok", sinc
        feita = c.consultar_admin(f"SELECT concluido FROM {c.S}.carga_trabalho WHERE id = %s",
                                  (st["dono"][A_ONLINE],))[0]["concluido"]  # fmt: skip
        assert feita, "a carga concluída em A não chegou"
        r["detalhe"] = f"carga concluída em A e sincronizada ({sinc.get('estado')}), com a pasta fora"

    antes = {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)}
    with res.passo(ATV_AQ, M, "B devolve: senha da conta do pacote, base primeiro, depois as cargas; resumo") as r:
        _abrir_pasta(p, B, copia_b, "03-B-reabrir")
        s = p.devolver("04-B-devolver", [c.DEVOLVER], senha=senha)
        vistos = [v["dialogo"] for v in s.vistos or []]
        r["captura"] = next((v["captura"] for v in s.vistos if v["dialogo"] == "resumo"), None)
        assert vistos[:1] == ["senha"] and "devolver" in vistos and vistos[-1] == "resumo", (vistos, s.mensagens)
        # o fim do envio em B: o projeto original é de A (não está aqui), então um projeto em branco e a caixa
        assert s.lixeira and s.enviada and not os.path.exists(st["pasta_b"]), (s.enviada, s.mensagens)
        assert "-sincronizado-" in os.path.basename(s.enviada), s.enviada
        assert QgsProject.instance().fileName() == "" and p.p.pacote_ativo() is None
        assert any("não está neste computador" in m and "foi para a Lixeira" in m for m in s.perguntas), s.perguntas
        dados = portatil.ler(s.enviada)
        assert dados["estado"] == "devolvido", dados
        depois = {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)}
        novas = [x for k, x in depois.items() if k not in antes]
        assert len(novas) == 1 and novas[0]["nome"] == NOVA, novas
        assert B_APAGA not in depois and depois[B_ALTERA]["nome"] == st["nome_b"], "a base não voltou"
        cod = p.cod_usuario
        mexidas = [novas[0], depois[B_ALTERA]]
        assert all(x.get("id_usuario") == cod for x in mexidas), [x.get("id_usuario") for x in mexidas]
        cargas = {
            x["id"]: x["concluido"]
            for x in c.consultar_admin(
                f"SELECT id, concluido FROM {c.S}.carga_trabalho WHERE id = ANY(%s)", (list(st["dono"].values()),)
            )
        }
        assert cargas[st["dono"][B_ALTERA]] and cargas[st["dono"][A_ONLINE]], cargas
        oc = c.consultar_admin(f"SELECT responsavel FROM {c.S}.cq_inspecao WHERE uuid = %s::uuid", (st["ocorrencia"],))
        assert oc and oc[0]["responsavel"] == p.conta, oc
        m = _marca(st["uid"])
        assert len(m) == 1 and m[0]["usuario"] == p.conta, m
        assert config.credenciais(bat.amb) is None, "o Enviar edições configurou uma conta em B"
        st["depois_r1"] = _retrato(st["le"], st["le_cq"])
        textos = next((v["textos"] for v in s.vistos if v["dialogo"] == "resumo"), [])
        r["detalhe"] = (f"diálogos {vistos}; base: 1 nova, 1 alterada, 1 apagada, com a conta do pacote (id_usuario "
                        f"da Pessoa 1); cargas de B e de A concluídas; ocorrência no banco; 1 marca no sync_log; "
                        f"resumo: {' / '.join(textos[:8])}")  # fmt: skip

    with res.passo(ATV_AQ, M, "cópia velha da pasta: aberta e devolvida, é recusada e o banco não muda") as r:
        s = _abrir_pasta(p, B, os.path.join(st["velha"], st["copia_nome"]), "05-velha-abrir")
        s = p.devolver("06-velha-devolver", [c.DEVOLVER], senha=senha)
        vistos = [v["dialogo"] for v in s.vistos or []]
        recusa = next((m for m in s.mensagens if "cópia velha da pasta" in m), None)
        assert recusa and "devolver" not in vistos, (vistos, s.mensagens)
        assert _retrato(st["le"], st["le_cq"]) == st["depois_r1"], "o banco mudou com a cópia velha"
        assert portatil.ler(st["velha"]).get("copia_antiga"), "a cópia velha não ficou marcada"
        assert p.camada(TABELA).providerType() == "postgres", "as camadas da cópia velha não voltaram ao banco"
        r["captura"] = c.capturar_mensagem(recusa, bat.captura("06-velha-recusada.png"), 1, bat.anon)
        r["detalhe"] = f"diálogos {vistos}; mensagem: {recusa}"
    QgsProject.instance().clear()


# --- rodada 2: A leva, B2 (outra conta) trabalha, A devolve -----------------------------------------------------------
def _rodada2(bat, sup, p, A, B2, st):
    from feixe.base_offline import portatil
    from feixe.core import config
    from feixe.core.dados.local import cargas as lc
    from qgis.core import QgsProject

    res = bat.res
    M = "pasta do trabalho (rodada 2)"
    with res.passo(ATV_AQ, M, "A abre o projeto original e leva de novo (outra pasta)") as r:
        _abrir_em_a(p, A)
        p.reabrir_projeto(p.projeto_arquivo)
        p.projeto_aberto("07-A-original")
        assert p.camada(TABELA).providerType() == "postgres"
        s = p.trabalhar_offline("08-A-levar-2", destino=os.path.join(p.pendrive(), "rodada2"))
        assert s.pasta and s.gpkg, (s.mensagens, s.erro, s.perguntas)
        dados = portatil.ler(s.pasta)
        st2 = {"pasta": s.pasta, "copia_nome": dados["arquivo"], "uid": dados["uuid"]}
        QgsProject.instance().clear()
        st2["pasta_b2"] = os.path.join(B2.disco, "pendrive", os.path.basename(s.pasta))
        shutil.copytree(s.pasta, st2["pasta_b2"])
        r["detalhe"] = f"pasta {os.path.basename(s.pasta)} (pacote {dados['uuid'][:8]}…) copiada para B2"
    if r["ok"] is not True:
        return

    outra = B2.conta
    copia_b2 = os.path.join(st2["pasta_b2"], st2["copia_nome"])
    with res.passo(ATV_AQ, M, "B2 (outra conta configurada) abre a pasta com a conta do pacote e trabalha") as r:
        s = _abrir_pasta(p, B2, copia_b2, "09-B2-abrir")
        assert p.p.conta_efetiva() == p.conta and p.p.credenciais_efetivas() is None, "a senha de B2 valeu"
        assert (config.credenciais(bat.amb) or ("",))[0] == outra, "a conta configurada em B2 mudou"
        assert any("Trabalho levado pelo usuário" in m for m in s.mensagens), s.mensagens
        with p.ws.transacao() as ex:
            lc.concluir(ex, st["dono"][B2_ALTERA])
        lyr = p.camada(TABELA)
        f = next(lyr.getFeatures(f'"id" = {B2_ALTERA}'))
        st2["nome_b2"] = f"{f['nome']}{MARCA_B2}"
        c.editar(lyr, alterar={B2_ALTERA: {"nome": st2["nome_b2"]}})
        assert p.alteracoes() == 1, p.alteracoes()
        QgsProject.instance().clear()
        ws_outra = os.path.join(B2.raiz, "dev", outra, "workspace.gpkg")
        assert not os.path.exists(ws_outra), "o workspace da conta de B2 foi criado ou mexido"
        assert (config.credenciais(bat.amb) or ("",))[0] == outra
        r["detalhe"] = "conta do pacote valeu sem mexer na de B2; 1 carga concluída e 1 feição alterada offline"
    if r["ok"] is not True:
        return

    with res.passo(ATV_AQ, M, "a pasta volta para A, que devolve (conta configurada = a do pacote: sem senha)") as r:
        de_volta = os.path.join(c.TEMP, "pendrive", "de-volta", os.path.basename(st2["pasta"]))  # o pendrive volta
        shutil.copytree(st2["pasta_b2"], de_volta)
        _abrir_pasta(p, A, os.path.join(de_volta, st2["copia_nome"]), "10-A-abrir-2")
        assert p.p.pacote_ativo() is not None and p.p.credenciais_efetivas() is not None
        s = p.devolver("11-A-devolver-2", [c.DEVOLVER])
        vistos = [v["dialogo"] for v in s.vistos or []]
        assert "senha" not in vistos and "devolver" in vistos and vistos[-1] == "resumo", (vistos, s.mensagens)
        # o fim do envio em A: o projeto original abre e a pasta vai para a Lixeira
        assert s.lixeira and s.enviada and not os.path.exists(de_volta), (s.enviada, s.perguntas)
        assert QgsProject.instance().fileName() == p.projeto_arquivo, QgsProject.instance().fileName()
        assert portatil.ler(s.enviada)["estado"] == "devolvido"
        linha = {x["id"]: x for x in c.linhas_base(ESQUEMA, TABELA)}[B2_ALTERA]
        assert linha["nome"] == st2["nome_b2"] and linha.get("id_usuario") == p.cod_usuario, linha
        concl = c.consultar_admin(f"SELECT concluido FROM {c.S}.carga_trabalho WHERE id = %s",
                                  (st["dono"][B2_ALTERA],))[0]["concluido"]  # fmt: skip
        assert concl, "a carga concluída em B2 não chegou"
        m = _marca(st2["uid"])
        assert len(m) == 1 and m[0]["usuario"] == p.conta, m
        r["captura"] = next((v["captura"] for v in s.vistos if v["dialogo"] == "resumo"), None)
        r["detalhe"] = (f"diálogos {vistos}; feição alterada em B2 gravada com a conta do pacote; carga concluída; "
                        "marca no sync_log")  # fmt: skip
    QgsProject.instance().clear()


if __name__ == "__main__":
    linhas = rodar()
    falhas = sum(1 for x in linhas if x["ok"] is False)
    print(f"{len(linhas)} passos, {falhas} falhas")
    c.encerrar_qgis(1 if falhas else 0)
