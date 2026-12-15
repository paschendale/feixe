-- 016: quem pode levar trabalho (base offline). O supervisor decide, pessoa por pessoa, na tela Equipe; o plugin só
-- mostra Levar trabalho a quem tem a permissão e confere de novo no banco ao levar. Enviar edições nunca depende dela:
-- quem perdeu a permissão com trabalho levado continua enviando. Começa desligada para todos. Compatível com
-- PostgreSQL 9.6. Idempotente.

ALTER TABLE mapcartacomp.usuario_feixe ADD COLUMN IF NOT EXISTS pode_offline boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN mapcartacomp.usuario_feixe.pode_offline IS
    'Pode levar trabalho para outro computador (base offline). Decidido pelo supervisor da UF da pessoa.';
