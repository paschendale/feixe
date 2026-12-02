-- 001: schema do Feixe e controle de versão das migrações.
-- Compatível com PostgreSQL 9.6. Idempotente: pode ser executado de novo sem efeito.
-- Em produção e homologação o schema é criado pela DBA, já com a role de administração como dona, e quem aplica não
-- tem CREATE no banco. No 9.6, CREATE SCHEMA IF NOT EXISTS confere o CREATE no banco antes de ver que o schema existe
-- ("permission denied for database"): por isso o schema só é criado quando falta (no dev e nos testes).

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'mapcartacomp') THEN
        CREATE SCHEMA mapcartacomp;
    END IF;
END
$$;

COMMENT ON SCHEMA mapcartacomp IS
    'Feixe: controle de cargas de trabalho da produção cartográfica (lotes, etapas, cargas, CQ). '
    'Usuários, projetos, escalas e articulação vêm de mapcartctrl e não são replicados aqui.';

CREATE TABLE IF NOT EXISTS mapcartacomp.schema_version (
    versao integer PRIMARY KEY,
    nome text NOT NULL,
    aplicado_em timestamptz NOT NULL DEFAULT now(),
    aplicado_por text NOT NULL DEFAULT current_user
);

COMMENT ON TABLE mapcartacomp.schema_version IS
    'Uma linha por migração aplicada (feixe/db/ccar/NNN_*.sql). O plugin compara max(versao) com a versão que espera.';
