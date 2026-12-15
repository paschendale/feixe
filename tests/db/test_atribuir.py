"""B5: equipe da UF e atribuição de cargas, pela camada de dados. Contas de teste criadas na transação (desfeita)."""

from __future__ import annotations

import psycopg2.extras
import pytest
from feixe.core.dados import ErroDados, ExecutorPg
from feixe.core.dados import cargas as dc
from feixe.core.dados import lotes as dl

from tests.db.migracoes import aplicar
from tests.db.test_regras import Cenario

pytestmark = pytest.mark.db


def _conta(cur, conta, lotacao="DF", perfil="O", ativa=True):
    cur.execute("SET LOCAL session_replication_role = replica")  # sem a sincronização do SGBC com as GGCs
    cur.execute(
        "INSERT INTO mapcartctrl.t_usuario (nom_contausuario, nom_usuario, dsc_lotacao, ind_contaativa) "
        "VALUES (%s, %s, %s, %s) RETURNING cod_usuario",
        (conta, f"Teste {conta}", lotacao, ativa),
    )
    cod = cur.fetchone()[0]
    if perfil:
        cur.execute(
            "INSERT INTO mapcartctrl.t_prd_perfil_usuarioprojeto (cd_usuario, cd_projeto, cd_perfil) "
            "VALUES (%s, 5, %s)",
            (cod, perfil),
        )
    cur.execute("SET LOCAL session_replication_role = origin")


@pytest.fixture
def amb(banco):
    aplicar(banco)
    with banco.cursor() as cur, banco.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as dcur:
        cen = Cenario(cur)
        _conta(cur, "t_apm_a")
        _conta(cur, "t_apm_b", perfil="V")
        _conta(cur, "t_go", lotacao="GO")
        _conta(cur, "t_inativo", ativa=False)
        _conta(cur, "t_consulta", perfil="C")
        yield cen, ExecutorPg(dcur)


def _recusa(ex, fn, *args, **kw):
    ex.cur.execute("SAVEPOINT s")
    with pytest.raises(ErroDados) as e:
        fn(ex, *args, **kw)
    ex.cur.execute("ROLLBACK TO SAVEPOINT s")
    return e.value


def _resp(ex, ids):
    return [r["responsavel"] for r in ex.todos(
        "SELECT responsavel FROM mapcartacomp.carga_trabalho WHERE id = ANY(%s) ORDER BY id", (ids,))]  # fmt: skip


def test_equipe_da_uf_so_com_contas_aptas(amb):
    _, ex = amb
    contas = {e["conta"] for e in dc.equipe(ex, "DF", 5)}
    assert {"t_apm_a", "t_apm_b"} <= contas
    assert not contas & {"t_go", "t_inativo", "t_consulta"}


def test_atribuir_folha_inteira_e_trocar_no_meio(amb):
    cen, ex = amb
    le = cen.passagem("aquisicao", "em_andamento")
    ids = [cen.carga(le, x=-44.5 + i * 0.05) for i in range(4)]
    feita = cen.carga(le, "t_apm_b", concluido=True, x=-44.3)
    r = dc.atribuir(ex, "DF", "t_apm_a", lote_etapas=[le])
    assert (r["atribuidas"], r["fora"]) == (4, 1)  # a concluída fica com quem a fez
    assert _resp(ex, ids + [feita]) == ["t_apm_a"] * 4 + ["t_apm_b"]
    # Troca no meio: duas passam para b; depois as que ainda são de a voltam para disponível.
    dc.atribuir(ex, "DF", "t_apm_b", ids=ids[:2])
    r = dc.atribuir(ex, "DF", None, lote_etapas=[le], de="t_apm_a")
    assert r["atribuidas"] == 2 and _resp(ex, ids) == ["t_apm_b", "t_apm_b", None, None]
    r = dc.atribuir(ex, "DF", "t_apm_a", lote_etapas=[le], so_disponiveis=True)
    assert r["atribuidas"] == 2 and _resp(ex, ids) == ["t_apm_b", "t_apm_b", "t_apm_a", "t_apm_a"]


def test_recusas(amb):
    cen, ex = amb
    le = cen.passagem("aquisicao", "em_andamento")
    c = cen.carga(le)
    for conta in ("t_go", "t_inativo", "t_consulta", "ninguem"):
        assert "não pode receber" in _recusa(ex, dc.atribuir, "DF", conta, ids=[c]).mensagem
    assert _recusa(ex, dc.atribuir, "DF", "t_apm_a").status == 400
    assert dc.atribuir(ex, "GO", "t_apm_a", ids=[c])["atribuidas"] == 0  # carga de outra UF não muda
    cen.mudar(le, "concluida")
    assert dc.atribuir(ex, "DF", "t_apm_a", ids=[c])["atribuidas"] == 0  # etapa encerrada não muda


def _vizinhas(cen, ex):
    """Folhas 2534 e 2535 com as cargas pela grade de 5 km: as células da borda comum estão nas duas (D-188)."""
    ex.executar(
        "UPDATE mapcartacomp.atividade SET geracao = 'grade', grade_nivel = 5000 WHERE id = %s",
        (cen.ativ["aquisicao"],),
    )
    le = cen.passagem("aquisicao")
    vizinha = ex.um("SELECT id_articulacao_scn AS id FROM mapcartctrl.v_articulacao_scn_100000 WHERE cd_mi = '2535'")
    lote = dl.criar_folhas(ex, "DF", cen.fluxo, [vizinha["id"]])["criados"][0]["id_lote"]
    le2 = ex.um("SELECT id FROM mapcartacomp.lote_etapa WHERE id_lote = %s", (lote,))["id"]
    dc.preparar(ex, "DF", [le, le2])
    return le, le2


def _celulas(ex, le, responsavel=None):
    return {
        r["geocodigo"]: r
        for r in ex.todos(
            "SELECT id, geocodigo, responsavel, concluido FROM mapcartacomp.carga_trabalho WHERE id_lote_etapa = %s",
            (le,),
        )
        if responsavel is None or r["responsavel"] == responsavel
    }


def test_mesma_celula_nao_fica_duas_vezes_com_a_mesma_pessoa(amb):
    """D-192: quem recebe duas folhas vizinhas fica com a célula da borda numa só; com outra pessoa, nas duas."""
    cen, ex = amb
    le, le2 = _vizinhas(cen, ex)
    a, b = _celulas(ex, le), _celulas(ex, le2)
    comuns = sorted(set(a) & set(b))
    assert comuns
    dc.atribuir(ex, "DF", "t_apm_a", lote_etapas=[le])
    feita = comuns[0]
    ex.executar("UPDATE mapcartacomp.carga_trabalho SET concluido = true, concluido_em = now() WHERE id = %s",
                (a[feita]["id"],))  # fmt: skip
    r = dc.atribuir(ex, "DF", "t_apm_a", lote_etapas=[le2])
    # As da borda ficam na folha que a pessoa já tinha (a concluída também); a vizinha perde as repetidas.
    assert r["repetidas"] == len(comuns) and r["atribuidas"] == len(b) - len(comuns)
    assert set(_celulas(ex, le, "t_apm_a")) == set(a)
    assert set(_celulas(ex, le2)) == set(b) - set(comuns)
    # Outra pessoa na vizinha: a célula da borda é feita duas vezes, como em D-188.
    dc.atribuir(ex, "DF", None, lote_etapas=[le2])
    dc.atribuir(ex, "DF", "t_apm_b", lote_etapas=[le], so_disponiveis=True)
    assert dc.atribuir(ex, "DF", "t_apm_b", lote_etapas=[le2])["repetidas"] == 0


def test_duas_folhas_de_uma_vez_ficam_com_uma_carga_por_celula(amb):
    cen, ex = amb
    le, le2 = _vizinhas(cen, ex)
    a, b = _celulas(ex, le), _celulas(ex, le2)
    comuns = set(a) & set(b)
    r = dc.atribuir(ex, "DF", "t_apm_a", lote_etapas=[le, le2])
    assert r["repetidas"] == len(comuns) and r["atribuidas"] == len(set(a) | set(b))
    assert set(_celulas(ex, le)) == set(a) and set(_celulas(ex, le2)) == set(b) - comuns  # fica a mais antiga


def test_fora_da_equipe_sai_das_escolhas_e_volta(amb):
    """D-194: quem o supervisor tira da equipe some das escolhas e não recebe cargas nem fila, mas continua na equipe
    completa (para o push aceitar o que já tem) e com as cargas pendentes; ao voltar, recebe de novo."""
    from feixe.core.dados import filas as dfi

    cen, ex = amb
    le = cen.passagem("aquisicao", "em_andamento")
    minhas = [cen.carga(le, "t_apm_b", x=-44.5), cen.carga(le, x=-44.45)]
    outra = cen.passagem("aquisicao", "pendente", instancia=2)
    cen.carga(outra, x=-44.4)
    dfi.adicionar(ex, "DF", "t_apm_b", outra, puxar_agora=False)

    r = dc.marcar_fora(ex, "DF", "t_apm_b", True)
    assert (r["fora_da_equipe"], r["pendentes"]) == (True, 1)
    assert [f["id_lote_etapa"] for f in r["sairam_da_fila"]] == [outra]
    assert "t_apm_b" not in {e["conta"] for e in dc.equipe(ex, "DF", 5)}
    completa = {e["conta"]: e["fora_da_equipe"] for e in dc.equipe(ex, "DF", 5, com_fora=True)}
    assert completa["t_apm_b"] is True and completa["t_apm_a"] is False
    assert _resp(ex, minhas[:1]) == ["t_apm_b"]  # as pendentes ficam com a pessoa
    assert "fora da equipe" in _recusa(ex, dc.atribuir, "DF", "t_apm_b", ids=[minhas[1]]).mensagem
    assert "fora da equipe" in _recusa(ex, dfi.adicionar, "DF", "t_apm_b", outra).mensagem

    dc.marcar_fora(ex, "DF", "t_apm_b", False)
    assert dc.atribuir(ex, "DF", "t_apm_b", ids=[minhas[1]])["atribuidas"] == 1
    # Fora da UF ou sem perfil não se marca.
    assert _recusa(ex, dc.marcar_fora, "DF", "t_go", True).status == 404


def test_pode_levar_trabalho_liga_desliga_e_tolera_o_banco_sem_a_coluna(amb):
    """Migração 016: o supervisor libera quem leva trabalho; começa desligado, a equipe mostra, a leitura do plugin
    acompanha. Sem a coluna (banco antes da 016), a equipe e a leitura seguem, com todos sem a permissão."""
    from feixe.core import permissao_offline as po

    _, ex = amb
    assert {e["conta"]: e["pode_offline"] for e in dc.equipe(ex, "DF", 5, com_fora=True)}["t_apm_a"] is False
    assert po.ler(ex, "t_apm_a") is False and po.tem_coluna(ex) is True
    assert dc.marcar_pode_offline(ex, "DF", "t_apm_a", True) == {"conta": "t_apm_a", "pode_offline": True}
    assert {e["conta"]: e["pode_offline"] for e in dc.equipe(ex, "DF", 5)}["t_apm_a"] is True
    assert po.ler(ex, "t_apm_a") is True and po.ler(ex, "t_apm_b") is False
    dc.marcar_pode_offline(ex, "DF", "t_apm_a", False)
    assert po.ler(ex, "t_apm_a") is False
    assert _recusa(ex, dc.marcar_pode_offline, "DF", "t_go", True).status == 404

    ex.cur.execute("ALTER TABLE mapcartacomp.usuario_feixe DROP COLUMN pode_offline")
    assert po.tem_coluna(ex) is False and po.ler(ex, "t_apm_a") is False
    assert {e["pode_offline"] for e in dc.equipe(ex, "DF", 5, com_fora=True)} == {False}
    assert "ainda não tem" in _recusa(ex, dc.marcar_pode_offline, "DF", "t_apm_a", True).mensagem
