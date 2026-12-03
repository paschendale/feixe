-- 012: equipe da unidade (D-194). (1) Fora da equipe: o supervisor tira das escolhas (atribuir, filas, distribuir)
-- quem tem perfil no SGBC mas não trabalha na unidade; a pessoa continua com acesso, com as cargas que já tem e no
-- histórico. (2) Sub-equipes: grupos com nome, da unidade, com as pessoas que trabalham numa etapa do fluxo; ao
-- distribuir, a sugestão sai primeiro da sub-equipe da etapa. Uma sub-equipe por etapa. Sem sincronização (é
-- planejamento do supervisor, online). Compatível com PostgreSQL 9.6. Idempotente.

ALTER TABLE mapcartacomp.usuario_feixe ADD COLUMN IF NOT EXISTS fora_da_equipe boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN mapcartacomp.usuario_feixe.fora_da_equipe IS
    'Fora das escolhas de quem recebe cargas e amostras na UF da pessoa; não tira acesso nem cargas.';

CREATE TABLE IF NOT EXISTS mapcartacomp.sub_equipe (
    id serial PRIMARY KEY,
    uuid uuid NOT NULL UNIQUE,
    uf char(2) NOT NULL CHECK (uf ~ '^[A-Z]{2}$'),
    nome text NOT NULL CHECK (btrim(nome) <> ''),
    criado_em timestamptz NOT NULL DEFAULT now(),
    criado_por text NOT NULL DEFAULT current_user,
    atualizado_em timestamptz NOT NULL DEFAULT now(),
    atualizado_por text NOT NULL DEFAULT current_user,
    UNIQUE (uf, nome)
);

COMMENT ON TABLE mapcartacomp.sub_equipe IS
    'Grupo de pessoas da unidade que trabalha em certas etapas dos fluxos (fluxo_etapa.id_sub_equipe): prioridade ao '
    'distribuir, nunca filtro.';

CREATE TABLE IF NOT EXISTS mapcartacomp.sub_equipe_pessoa (
    id_sub_equipe integer NOT NULL REFERENCES mapcartacomp.sub_equipe (id) ON DELETE CASCADE,
    usuario text NOT NULL REFERENCES mapcartctrl.t_usuario (nom_contausuario),
    criado_em timestamptz NOT NULL DEFAULT now(),
    criado_por text NOT NULL DEFAULT current_user,
    PRIMARY KEY (id_sub_equipe, usuario)
);

CREATE INDEX IF NOT EXISTS sub_equipe_pessoa_usuario ON mapcartacomp.sub_equipe_pessoa (usuario);

-- A FK à parte: no 9.6, ADD COLUMN IF NOT EXISTS ... REFERENCES cria outra constraint a cada reaplicação.
ALTER TABLE mapcartacomp.fluxo_etapa ADD COLUMN IF NOT EXISTS id_sub_equipe integer;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fluxo_etapa_id_sub_equipe_fkey'
                   AND conrelid = 'mapcartacomp.fluxo_etapa'::regclass) THEN
        ALTER TABLE mapcartacomp.fluxo_etapa ADD CONSTRAINT fluxo_etapa_id_sub_equipe_fkey
            FOREIGN KEY (id_sub_equipe) REFERENCES mapcartacomp.sub_equipe (id) ON DELETE SET NULL;
    END IF;
END
$$;

COMMENT ON COLUMN mapcartacomp.fluxo_etapa.id_sub_equipe IS
    'Sub-equipe que faz a etapa: a sugestão de quem recebe sai dela primeiro. Nula = toda a equipe da unidade.';

DROP TRIGGER IF EXISTS t00_atualizado ON mapcartacomp.sub_equipe;
CREATE TRIGGER t00_atualizado BEFORE UPDATE ON mapcartacomp.sub_equipe
    FOR EACH ROW EXECUTE PROCEDURE mapcartacomp.f_tocar_atualizado();
