"""Só no ambiente de dev: as contas que entram no banco, com nome e papel, para o seletor "Entrar como" do diálogo de
usuário e senha. O banco de dev é uma cópia da homologação em que cada pessoa da unidade tem uma conta de teste com a
mesma senha; a lista é lida com a credencial que já estiver à mão (a salva ou a digitada). Em homologação e produção
o seletor não existe.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional

from . import papeis

SQL_CONTAS = """
SELECT r.rolname AS conta, u.nom_usuario::text AS nome,
       coalesce(string_agg(DISTINCT p.cd_perfil::text, ''), '') AS perfis,
       coalesce(bool_or(f.gerente), false) AS gerente
  FROM pg_roles r
  JOIN mapcartctrl.t_usuario u ON u.nom_contausuario = r.rolname
  LEFT JOIN mapcartctrl.t_prd_perfil_usuarioprojeto p ON p.cd_usuario = u.cod_usuario
  LEFT JOIN mapcartacomp.usuario_feixe f ON f.usuario = u.nom_contausuario
 WHERE r.rolcanlogin
 GROUP BY r.rolname, u.nom_usuario
"""


def papel(perfis: str, gerente: bool) -> Optional[str]:
    """O papel mais amplo da pessoa, na ordem do cabeçalho do painel (gerente, supervisor, avaliador...)."""
    tem = {papeis.papel_do_perfil(p) for p in (perfis or "")}
    if gerente:
        tem.add("gerente")
    return next((x for x in papeis.PRECEDENCIA if x in tem), None)


def rotular(linhas: Iterable[Dict]) -> List[Dict]:
    """Linhas do banco -> [{conta, nome, papel, rotulo}], pelo nome."""
    out = []
    for r in linhas:
        p = papel(r.get("perfis") or "", bool(r.get("gerente")))
        nome = (r.get("nome") or "").strip() or r["conta"]
        rotulo = f"{nome} · {r['conta']}" + (f" · {papeis.ROTULO[p]}" if p else "")
        out.append({"conta": r["conta"], "nome": nome, "papel": p, "rotulo": rotulo})
    return sorted(out, key=lambda c: (c["nome"].casefold(), c["conta"]))


def listar(amb, usuario: str, senha: str) -> List[Dict]:
    """Contas com login no banco de dev. Conexão própria (fora do pool), com a credencial dada."""
    from . import db

    conn = db.conectar(amb, usuario, senha)
    try:
        with conn, conn.cursor() as cur:
            cur.execute(SQL_CONTAS)
            cols = [d[0] for d in cur.description]
            return rotular(dict(zip(cols, linha)) for linha in cur.fetchall())
    finally:
        conn.close()
