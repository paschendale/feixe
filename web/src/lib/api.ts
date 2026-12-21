// Cliente da API local do plugin. O token chega na URL de abertura (?token=...) e fica na sessionStorage.
const CHAVE = 'feixe.token'

export function token(): string {
  const url = new URL(window.location.href)
  const daUrl = url.searchParams.get('token')
  if (daUrl) {
    sessionStorage.setItem(CHAVE, daUrl)
    url.searchParams.delete('token')
    window.history.replaceState({}, '', url.pathname + url.search + url.hash)
  }
  return sessionStorage.getItem(CHAVE) ?? ''
}

class ErroApi extends Error {
  status: number
  constructor(status: number, mensagem: string) {
    super(mensagem)
    this.status = status
  }
}

export async function api<T = unknown>(caminho: string, init: RequestInit = {}): Promise<T> {
  const r = await fetch(caminho, {
    ...init,
    headers: { 'Content-Type': 'application/json', 'X-Feixe-Token': token(), ...(init.headers ?? {}) },
  })
  const corpo = await r.json().catch(() => ({}))
  if (!r.ok) throw new ErroApi(r.status, (corpo as { erro?: string }).erro ?? r.statusText)
  return corpo as T
}

export type Status = {
  ambiente: string
  rotulo_ambiente: string
  cor_ambiente: string
  banco: string
  credencial: boolean
  versao_plugin: string
  qgis: string
  clientes_sse: number
  online: boolean
  usuario: string | null
  detalhe: string
  sincronizacao?: EstadoSincronizacao
  atualizacao?: Atualizacao
  // Recursos que o build pode desligar (`feixe/core/recursos.py`). Ciência de erros: desligada desde a rc.14 (D-218).
  // Base offline: o Modo Offline na barra do QGIS; ligada, a Equipe mostra quem o supervisor libera para usá-lo.
  recursos?: { ciencia: boolean; base_offline?: boolean }
}

// Aviso de atualização e versão obrigatória (D-163): vem em /api/status e no evento SSE `atualizacao`.
export type Atualizacao = {
  estado: 'em_dia' | 'disponivel' | 'obrigatoria' | 'desconhecido'
  atual: string
  mais_recente: string | null
  minima: string | null
  notas: string
  zip: string | null
}

// Estado da sincronização do workspace com a CCAR (C3): vem em /api/status e no evento SSE `sincronizacao`.
export type EstadoSincronizacao = {
  online: boolean | null
  em_andamento: boolean
  ultima_sincronizacao: string | null
  ultima_tentativa: string | null
  ultimo_estado: 'ok' | 'offline' | 'erro' | null
  mensagem: string | null
  pendentes: number | null
}

export type Folha = {
  id: number
  cd_mi: string
  nm_carta: string | null
  nomenclatura: string
  xmin: number
  ymin: number
  xmax: number
  ymax: number
}

export type Papel = 'gerente' | 'supervisor' | 'avaliador' | 'operador' | 'consulta'

export type Eu = {
  conta: string
  cadastrada: boolean
  nome: string
  siape: number | null
  lotacao: string | null
  uf: string | null
  elegivel: boolean
  perfis: { cod_projeto: number; projeto: string; perfil: string | null; papel: Papel | null }[]
  papeis: Papel[]
  papel: Papel | null
  papel_rotulo: string
  gerente: boolean
}

export type Carga = {
  id: number
  uuid: string
  id_lote_etapa: number
  id_lote: number
  folha_revisao: string
  tema: string
  etapa: string
  atividade: string
  geocodigo: string | null
  concluido: boolean
  concluido_em: string | null
  situacao_etapa: string
}

export type Progresso = { id_lote_etapa: number; folha_revisao: string; concluidas: number; total: number }

export type Passagem = {
  id_lote_etapa: number
  id_lote: number
  folha_revisao: string
  tema: string
  etapa: string
  situacao: 'pendente' | 'em_andamento' | 'concluida' | 'pulada'
  total: number
  concluidas: number
  ultima_conclusao: string | null
}

export type ResumoCargas = {
  concluidas: number
  desde: string | null
  pendentes: number
  folhas_pendentes: number
  passagens: Passagem[]
  // Workspace ainda sem o primeiro pull (C3): a lista vazia não quer dizer "sem cargas".
  preparando?: boolean
}

export type StatusNacional = 'PLANEJADA' | 'EM_PRODUCAO' | 'EM_CQ' | 'ENTREGUE_GCQ' | 'CONCLUIDA' | 'DEVOLVIDA'

export type Lote = {
  id: number
  tipo: 'folha' | 'livre'
  nome: string
  folha_revisao: string
  cod_projeto: number
  projeto: string
  id_tema: number
  tema: string
  uf: string
  status_nacional: StatusNacional
  etapa: string | null
  fase: string | null
  situacao: string | null
  revisao_atual: number
  cargas_total: number | null
  cargas_concluidas: number | null
  perc_concluidas: number | null
  responsavel_principal: string | null
  responsavel_nome: string | null
  ultimo_cq_resultado: string | null
  id_lote_etapa_atual: number | null
  id_fluxo: number
}

export type PassagemLote = {
  id: number
  id_fluxo_etapa: number
  expor_ocorrencias: boolean
  etapa: string
  fase: string
  ordem: number
  instancia: number
  revisao: number | null
  situacao: string
  resultado: string | null
  iniciada_em: string | null
  concluida_em: string | null
  cargas_total: number
  cargas_concluidas: number
}

export type Fluxo = {
  id: number
  nome: string
  cod_projeto: number
  projeto: string
  id_tema: number
  tema: string
  primeira_etapa: string | null
}

export type ResultadoCriacao = {
  tema: string
  criados: { cd_mi?: string; nome?: string; id_lote: number; id_lote_etapa?: number }[]
  existentes: { cd_mi: string; id_lote: number; uf: string }[]
  preparo?: Preparo
}

// O que o Feixe fez sozinho depois de abrir passagens (D-109): cargas geradas, etapas sem atividade iniciadas e avisos.
type PassagemPreparada = { id_lote_etapa: number; folha_revisao: string; etapa: string }
// No CQ, `planos` = quantos planos de amostragem saíram com o padrão da etapa (D-136) e `gravadas` = as amostras;
// `cq_sem_padrao` = a etapa não tem nível e LQA padrão, e os planos se criam na gaveta.
export type Preparo = {
  // Na correção de inspeção (D5), `ocorrencias` = quantas a tratar na carga da folha.
  geradas: (PassagemPreparada & { gravadas: number; planos?: number; ocorrencias?: number })[]
  // `nada_a_tratar`: correção de inspeção sem ocorrência por tratar (D5), que começa já e vai para Esperando você.
  iniciadas: (PassagemPreparada & { nada_a_tratar?: boolean })[]
  avisos: (PassagemPreparada & { aviso: string; cq_sem_padrao?: boolean })[]
  erro?: string
}

// --- Planos de amostragem do CQ (D2) ---

// Planos convertidos do DF podem vir sem N, nível ou Ac (só o Feixe grava todos).
export type PlanoCQ = {
  id: number
  id_atividade: number
  atividade: string
  elemento: string | null
  N: number | null
  nivel: string | null
  letra: string | null
  n: number
  ac: number | null
  lqa: number
  fracao_critica: number | null
  semente: number
  universo: string | null
  resultado: string
  amostras: number
  avaliadas: number
  nao_conformes: number
  distribuidas: number
  inspecao_completa: boolean
  pode_refazer: boolean
  motivo_refazer: string | null
} & ResultadoPlano

// Resultado de um plano (D4): a frase ("Comissão: 2 não conformes, aceita até 0"), o que falta avaliar e o nível de
// conformidade (percentual de não conformes nas avaliadas contra a fração crítica gravada no plano, D-62).
export type ResultadoPlano = {
  id: number
  atividade: string
  elemento: string | null
  n: number
  ac: number | null
  fracao_critica: number | null
  // A régua do plano (D-193): população N, nível, letra-código e LQA, para a conta do Ac ficar à vista.
  N?: number | null
  nivel?: string | null
  letra?: string | null
  lqa?: number | null
  resultado: string
  amostras: number
  avaliadas: number
  nao_conformes: number
  sem_avaliador: number
  na_fila: number
  faltam: number
  sem_ac: boolean
  excede: boolean
  frase: string
  resumo: string
  conformidade: { observado: number | null; fracao_critica: number | null; situacao: 'dentro' | 'acima' | null; leitura: string }
}

export type ResultadoCQ = 'pendente' | 'aprovado' | 'reprovado' | 'sem_ac' | 'sem_planos'

// Resultado da passagem de CQ: reprovado se algum plano reprovou; aprovado quando todos aprovaram e tudo foi avaliado.
export type ResultadoPassagemCQ = {
  resultado: ResultadoCQ
  amostras: number
  avaliadas: number
  faltam: number
  sem_avaliador: number
  na_fila: number
  frase: string
  resumo: string
}

export type AtividadeSemPlano = { id_atividade: number; atividade: string; elemento: string | null; fracao_critica: number | null; por_feicao: boolean }

export type PlanosCQ = {
  id_lote_etapa: number
  folha_revisao: string
  etapa: string
  situacao: string
  tipo: 'folha' | 'livre'
  padrao: { nivel: string | null; lqa: number | null; fracao_critica: number | null }
  planos: PlanoCQ[]
  sem_plano: AtividadeSemPlano[]
  resultado: ResultadoPassagemCQ
  // De quem é a fila em que a passagem está: as amostras dela contam em `na_fila`, não em `sem_avaliador`.
  fila_de: string | null
  // O fluxo mudou o LQA ou a fração crítica da etapa depois que os planos foram criados (D-193).
  regua_nova: { lqa: number; fracao_critica: number | null; frase: string; resultado_antes: ResultadoCQ; resultado_depois: ResultadoCQ; aviso: string | null } | null
}

// Régua nova do CQ (POST /api/cq_regua, D-193): por passagem aberta, o Ac antes e depois e o resultado.
export type ItemReguaCQ = {
  id_lote_etapa: number
  id_lote: number
  folha_revisao: string
  etapa: string
  muda: boolean
  resultado_antes?: ResultadoCQ
  resultado_depois?: ResultadoCQ
  frase?: string
  aviso?: string | null
  erro: string | null
  planos?: { id: number; elemento: string; letra: string | null; n: number; nao_conformes: number; ac_antes: number | null; ac_depois: number | null; muda: boolean }[]
}
export type ReguaCQ = { itens: ItemReguaCQ[]; mudam: number; mudam_resultado: number; previa: boolean }

// Prévia (ou plano gravado) devolvida por POST /api/lote_etapas/{id}/cq_plano.
export type PreviaCQ = {
  id_atividade: number
  atividade: string
  elemento: string | null
  N: number
  nivel: string
  lqa: number
  letra: string | null
  n: number
  ac: number
  inspecao_completa: boolean
  fracao_critica: number | null
  semente: number
  universo: string
  ja_sorteadas: number
  geocodigos: string[]
  previa: boolean
  refeito: boolean
}

// CQ da execução (D3a): amostras e ocorrências do workspace; as ocorrências da folha para o supervisor, da CCAR.
export type PlanoDaAmostra = { id: number; nivel: string | null; letra: string | null; N: number | null; n: number | null; ac: number | null; lqa: number | null; resultado: string }

export type Amostra = {
  id: number
  uuid: string
  id_cq_plano: number
  id_carga_trabalho: number
  status: 0 | 1 | null
  observacao: string | null
  avaliado_em: string | null
  avaliado_por: string | null
  avaliada: boolean
  id_lote_etapa: number
  id_lote: number
  folha_revisao: string
  tema: string | null
  etapa: string | null
  atividade: string | null
  elemento: string | null
  geocodigo: string | null
  concluido: boolean
  situacao_etapa: string
  xmin: number
  ymin: number
  xmax: number
  ymax: number
  ocorrencias: number
  plano: PlanoDaAmostra
}

export type ProximaAmostra = { carga: Carga; amostra: Amostra | null } | null

export type ResultadoAvaliacao = {
  amostra: Amostra
  carga: Carga
  progresso: Progresso
  fila: { id: number; id_lote: number; id_lote_etapa: number; folha_revisao: string; tema: string | null; atribuidas: number } | null
  proxima: ProximaAmostra
}

export type MotivoOcorrencia = 'registrada' | 'minha_carga' | 'correcao'

export type Ocorrencia = {
  id: number | null
  uuid: string
  id_lote: number
  id_lote_etapa: number | null
  id_carga_trabalho: number | null
  id_carga_avaliada: number | null
  elemento: string | null
  anotacao: string | null
  responsavel: string
  tratado: boolean
  tratado_em: string | null
  tratado_por: string | null
  ciente_em: string | null
  ciente_por: string | null
  criado_em: string
  x: number
  y: number
  folha_revisao: string
  etapa: string | null
  situacao_etapa: string | null
  minha: boolean
  sou_autor: boolean
  enviada: boolean
  pode_editar: boolean
  pode_ciente: boolean
  ciencia: boolean
  // Correção de inspeção (D5): estou com a folha na passagem de correção aberta, então marco e desmarco.
  pode_tratar: boolean
  revisao: number | null
  motivo: MotivoOcorrencia
}

export type OcorrenciaDaFolha = {
  ciencia: boolean
  id: number
  uuid: string
  id_lote_etapa: number | null
  id_carga_trabalho: number | null
  id_carga_avaliada: number | null
  elemento: string | null
  anotacao: string | null
  responsavel: string
  responsavel_nome: string
  autor: string | null
  autor_nome: string | null
  ciente_em: string | null
  ciente_por: string | null
  tratado: boolean
  tratado_em: string | null
  tratado_por: string | null
  criado_em: string
  x: number
  y: number
  revisao: number | null
  instancia: number | null
  situacao_etapa: string | null
  etapa: string | null
  folha_revisao: string
}

export type OcorrenciasDaFolha = { id_lote: number; itens: OcorrenciaDaFolha[]; total: number; pendentes: number; sem_ciente: number }

// Execução › CQ (D3d): minhas amostras por passagem de CQ e atividade (elemento). `total` = tamanho do plano;
// `outras` = as do plano com outro avaliador (o workspace só tem as minhas).
export type ResumoCQ = {
  id_lote_etapa: number
  id_lote: number
  folha_revisao: string
  tema: string | null
  etapa: string | null
  situacao: string
  aberta: boolean
  id_atividade: number
  atividade: string | null
  elemento: string | null
  id_cq_plano: number
  plano: { id: number; nivel: string | null; letra: string | null; N: number | null; n: number | null; ac: number | null; lqa: number | null }
  minhas: number
  total: number
  outras: number
  avaliadas: number
  nao_conformes: number
  pendentes: number
  ocorrencias: number
  ultima: string | null
}

// Para ciência (D-66): ocorrências que apontam uma carga minha. `avaliador` = nome do SGBC quando a CCAR respondeu.
export type OcorrenciaCiencia = Ocorrencia & { geocodigo_avaliada: string | null; avaliador: string }
export type ParaCiencia = { pendentes: OcorrenciaCiencia[]; cientes: OcorrenciaCiencia[]; dias: number }

// Execução › Correção (D5): as minhas folhas na correção de inspeção aberta, com as ocorrências da folha (todas as
// revisões). `so_folha`: a minha parte é só a varredura (a carga da folha); senão há cargas pela grade a concluir.
export type OcorrenciaCorrecao = Ocorrencia & { avaliador: string }
export type FolhaCorrecao = {
  id_lote: number
  id_lote_etapa: number
  folha_revisao: string
  tema: string | null
  etapa: string | null
  situacao: string
  total: number
  tratadas: number
  pendentes: number
  so_folha: boolean
  cargas_pendentes: number
  ocorrencias: OcorrenciaCorrecao[]
}
export type ProgressoCorrecao = { id_lote: number; id_lote_etapa: number; folha_revisao: string; total: number; tratadas: number; pendentes: number }
export type ResultadoTratar = {
  ocorrencia: Ocorrencia
  progresso: ProgressoCorrecao | null
  fila: { folha_revisao: string; atribuidas: number } | null
  proxima: Ocorrencia | null
}

export type PainelExecucao = {
  por_dia: { dia: string; n: number }[]
  cq: ResumoCQ[]
  ciencia: ParaCiencia
  correcao: FolhaCorrecao[]
  preparando?: boolean
}

export type FolhaDistribuir = {
  id_lote: number
  id_lote_etapa: number
  folha_revisao: string
  // Ainda não vem do servidor; sem ele, a UI diz "lote".
  tipo?: 'folha' | 'livre'
  tema: string
  etapa: string
  fase: string
  a_atribuir: number
  cargas: number
  na_fila_de: string | null
  anteriores: string[]
  com: { conta: string; nome: string; pendentes: number }[]
  sugerida: string | null
  // Sub-equipe da etapa (D-194): essas pessoas vêm primeiro na escolha; nula = toda a equipe.
  sub_equipe: { id: number; nome: string; contas: string[] } | null
}
export type PessoaDistribuir = { conta: string; nome: string; perfis: string | null; pendentes: number; na_fila: number }
export type SugestaoDistribuicao = { folhas: FolhaDistribuir[]; pessoas: PessoaDistribuir[] }

// CQ (D-147): as amostras de várias folhas juntas, repartidas entre avaliadores na proporção dos pesos (em amostras).
export type ElementoDistribuirCQ = { id_atividade: number; elemento: string; amostras: number; avaliadas: number }
export type SugestaoDistribuicaoCQ = {
  folhas: { id_lote: number; id_lote_etapa: number; folha_revisao: string; tipo?: 'folha' | 'livre'; tema: string; etapa: string; amostras: number; avaliadas: number; sem_avaliador: number }[]
  fora: { id_lote: number; folha_revisao?: string; motivo: string }[]
  elementos: ElementoDistribuirCQ[]
  total: number
  origem: 'atual' | 'ultima' | 'igual' | 'sub_equipe' | 'nenhuma'
  origem_folha: string | null
  sem_perfil_v: boolean
  sub_equipe: string | null
  // nao_avalia: as folhas desta seleção que a pessoa executou (ela fica só fora delas)
  pessoas: { conta: string; nome: string; pendentes: number; motivo: string | null; com: number; peso: number; nao_avalia: string[]; na_sub_equipe: boolean }[]
}
export type ResultadoDistribuicaoCQ = {
  previa: boolean
  movidas: number
  sem_avaliador: { folha_revisao: string; amostras: number }[]
  excluidos: { conta: string; nome: string; folhas: string[] }[]
  folhas: string[]
  elementos: ElementoDistribuirCQ[]
  pessoas: { conta: string; nome: string; total: number; avaliadas: number; recebe: number; perde: number; por_elemento: Record<string, number> }[]
}

export type ItemAvanco = {
  id_lote: number
  folha_revisao: string
  tema: string
  etapa: string | null
  concluir: boolean
  cargas: number
  pendentes: number
  proxima: string | null
  erro: string | null
  // Correção de inspeção (D5): ocorrências da folha ainda não tratadas (o diálogo avisa; quem decide é o supervisor).
  a_tratar: number
}
// Aprovar ou Nova revisão no CQ (D4): a prévia por folha e o que voltou ao confirmar.
export type DecisaoCQ = 'aprovar' | 'nova_revisao'
export type ItemDecisaoCQ = {
  id_lote: number
  folha_revisao: string
  tema: string
  id_lote_etapa: number | null
  etapa: string | null
  concluir: boolean
  resultado: ResultadoCQ
  frase: string
  resumo: string
  faltam: number
  proxima: string | null
  nova_folha: string | null
  autores: string[]
  aviso: string | null
  erro: string | null
}
export type ResultadoDecisaoCQ = {
  decididas: { id_lote: number; folha_revisao: string; resultado: ResultadoCQ }[]
  abertas: { id_lote: number; id_lote_etapa: number; etapa: string }[]
  erros: { id_lote: number; erro: string }[]
  preparo?: Preparo
}

export type ResultadoAvanco = {
  abertas: { id_lote: number; id_lote_etapa: number; etapa: string }[]
  erros: { id_lote: number; erro: string }[]
  preparo?: Preparo
}

export type Atividade = {
  id: number
  nome: string
  cod_projeto: number
  projeto: string
  id_tema: number
  tema: string
  fase: string
  fase_nome: string
  geracao: string | null
  grade_nivel: number | null
  id_medidadequalidade: number | null
  medida: string | null
  ativo: boolean
  ciencia: boolean
  em_uso: boolean
  tem_cargas: boolean
}

export type Tema = { id: number; nome: string; ativo: boolean; atividades: number }

export type Catalogo = {
  temas: Tema[]
  atividades: Atividade[]
  elementos_cq: { id: number; nome: string; nucleo: boolean; fracao_critica: number; ativo: boolean }[]
  fases: { codigo: string; nome: string; ordem: number; status_nacional: string }[]
  projetos: { cod_projeto: number; nome: string }[]
  geracoes: string[]
  niveis_grade: number[]
}

export type ResultadoGeracao = {
  resultados: { id_lote_etapa: number; folha_revisao: string; etapa: string; atividade: string; grade_nivel: number; celulas: number; gravadas: number }[]
  erros: { id_lote_etapa: number; erro: string }[]
}

export type EtapaFluxo = {
  id?: number
  ordem?: number
  fase: string
  fase_nome?: string
  nome: string
  obrigatoria: boolean
  repetivel: boolean
  conta_revisao: boolean
  fracao_critica: number | null
  nivel_inspecao: string | null
  lqa: number | null
  passagens?: number
  atividades: { id: number; nome: string; geracao?: string }[]
  // Sub-equipe que faz a etapa (D-194): a sugestão de quem recebe sai dela primeiro. Nula = toda a equipe.
  id_sub_equipe?: number | null
  sub_equipe?: string | null
}

export type FluxoCompleto = {
  id: number
  nome: string
  uf: string
  ativo: boolean
  cod_projeto: number
  projeto: string
  id_tema: number
  tema: string
  lotes: number
  etapas: EtapaFluxo[]
}

export type EstadoLote = {
  id: number
  status_nacional: StatusNacional
  situacao: string | null
  etapa: string | null
  sugestao: { id: number; nome: string; ordem: number } | null
  preparo?: Preparo
}

export type Historico = { em: string; acao: string; observacao: string | null; por: string; por_nome: string; etapa: string; instancia: number }

export type Pessoa = { conta: string; nome: string; perfis: string; pendentes: number; folhas: number; ultima: string | null; fora_da_equipe?: boolean; pode_offline?: boolean }
// Sub-equipes da unidade (D-194): pessoas que fazem certas etapas dos fluxos; prioridade ao distribuir, nunca filtro.
export type EtapaSubEquipe = { id: number; id_sub_equipe: number | null; nome: string; fase: string; ordem: number; id_fluxo: number; fluxo: string; ativo: boolean; abertas: number }
export type SubEquipe = { id: number; nome: string; pessoas: { conta: string; nome: string; fora_da_equipe: boolean }[]; etapas: EtapaSubEquipe[] }
export type ListaSubEquipes = { itens: SubEquipe[]; sem_sub_equipe: EtapaSubEquipe[] }
// Equipe › Tirar da equipe / Trazer de volta (D-194): as folhas que esperavam na fila da pessoa saem da fila.
export type ResultadoFora = { conta: string; fora_da_equipe: boolean; pendentes: number; folhas: number; sairam_da_fila: { id_lote_etapa: number; folha_revisao: string }[] }
// Equipe › Passar pendentes: cargas que foram na hora, as que ficaram a atribuir e as folhas que entraram na fila.
export type ResultadoPassar = {
  agora: number
  liberadas: number
  na_fila: { id_lote_etapa: number; folha_revisao: string; cargas: number }[]
  recebida: { id_lote_etapa: number; folha_revisao: string; atribuidas: number } | null
}

// --- Painel (D-103): Início por papel e abas da Supervisão ---

// Atividade em produção: o mesmo corte dos subgrupos do QGIS (as de CQ de um tema num grupo só).
export type GrupoAtividade = {
  chave: string
  rotulo: string
  id_tema: number
  tema: string
  fase: string
  atividades: number[]
  lotes: number[]
  pessoas: number
  total: number
  concluidas: number
  com_alguem: number
  a_atribuir: number
  na_fila: number
  concluidas_7d: number
}

export type LotePainel = { id_lote: number; responsaveis: string[]; quem: { conta: string; nome: string }[]; a_atribuir: number; na_fila: number; fila_de: string | null; fila_de_conta: string | null; ultima: string | null; iniciada_em: string | null }

export type PorElemento = { elemento: string; pendentes: number }

export type PessoaPainel = {
  conta: string
  nome: string
  pendentes: number
  concluidas_7d: number
  ultima: string | null
  grupos: string[]
  lotes: number[]
  // Pendentes por atividade em produção (chave do grupo): no CQ são amostras.
  por_grupo: Record<string, number>
  // Pendentes por lote e atividade: em Filas, o lote atual abre a fila da atividade.
  // No CQ, `elementos` reparte as amostras pendentes do lote por elemento; na produção vem vazio.
  por_lote: { id_lote: number; chave: string; pendentes: number; elementos: PorElemento[] }[]
}

// Amostras de CQ sem avaliador, por atividade (elemento), separadas das cargas a atribuir da produção (D-101).
export type AmostrasSemAvaliador = { id_atividade: number; atividade: string | null; elemento: string | null; tema: string | null; chave: string; amostras: number; lotes: number[] }

export type PainelSupervisao = {
  grupos: GrupoAtividade[]
  lotes: LotePainel[]
  pessoas: PessoaPainel[]
  status: Partial<Record<StatusNacional, number>>
  amostras_sem_avaliador: AmostrasSemAvaliador[]
}

export type GrupoEsperando = {
  tema: string
  etapa: string
  fluxo: string
  id_proxima: number | null
  proxima: string | null
  fase: string | null
  resultado: ResultadoCQ | null
  desde: string | null
  ate: string | null
  // Na correção de inspeção (D5), quantas ocorrências da folha foram tratadas; fora dela, nulo.
  folhas: { id_lote: number; folha_revisao: string; tipo?: 'folha' | 'livre'; situacao: string; desde: string | null; cq: (ResultadoPassagemCQ & { planos: ResultadoPlano[] }) | null; ocorrencias_tratadas: number | null }[]
}

export type PessoaLote = { conta: string | null; nome: string | null; total: number; concluidas: number; ultima: string | null }

// `ocorrencias`: as da folha, de todas as revisões (o andamento da correção de inspeção na gaveta, D5).
// `fila`: a etapa atual está na fila de alguém; as `cargas` sem responsável dela já têm destino (não são a atribuir).
export type LoteCompleto = Lote & { passagens: PassagemLote[]; pessoas: PessoaLote[]; fila: { conta: string; nome: string; cargas: number } | null; ocorrencias: { total: number; tratadas: number } }

// --- Fila de folhas por pessoa (B8, D-106) ---

export type ItemFila = {
  id: number
  responsavel: string
  nome: string
  ordem: number
  id_lote_etapa: number
  id_lote: number
  folha_revisao: string
  tema: string
  etapa: string
  situacao: string
  cargas: number
  a_atribuir: number
  // Trilha da fila (D-210): 'producao' ou 'cq-<id_tema>'; cada uma tem a sua ordem e anda sozinha.
  trilha: string
  trilha_rotulo: string
  // No CQ, as amostras a atribuir por elemento; na produção vem vazio.
  elementos: PorElemento[]
}

export type AtribuidaFila = { id: number; responsavel: string; nome: string; atribuida_em: string; atribuidas: number; folha_revisao: string; id_lote: number }

export type Filas = { itens: ItemFila[]; recentes: AtribuidaFila[] }

// --- Conflitos de sincronização (C5) ---

export type ResultadoSync = 'conflito_vencido' | 'conflito_perdido' | 'recusado'
export type QuemSync = { conta: string; nome: string } | null
export type ValorSync = { campo: string; rotulo: string; local: string; servidor: string; igual: boolean }

export type ItemSyncLog = {
  id: number
  em: string
  resultado: ResultadoSync
  tabela: string
  tipo: string
  uuid: string | null
  enviado_por: QuemSync
  alvo: {
    existe: boolean
    id_carga: number | null
    geocodigo: string | null
    id_lote: number | null
    id_lote_etapa: number | null
    folha: string | null
    tema: string | null
    etapa: string | null
    atividade: string | null
    responsavel_atual: QuemSync
    concluido_atual: boolean | null
  }
  local: { por: QuemSync; em: string | null; acao: string }
  servidor: { por: QuemSync; em: string | null; origem_em: string | null; acao: string } | null
  valores: ValorSync[]
  vencedor: 'local' | 'servidor'
  descartado: 'local' | 'servidor' | null
  motivo: string | null
  juntados: number
  frase: string
}

export type ListaSyncLog = { itens: ItemSyncLog[]; total: number; pagina: number; por_pagina: number; desde: string; ate: string }
export type ContagemSyncLog = { conflitos: number; recusas: number; total: number; dias: number }

export type MeuSyncLog = {
  id: number
  em: string
  resultado: 'conflito_perdido' | 'recusado'
  tipo: string
  alvo: { id: number | null; geocodigo: string | null; id_lote: number | null; id_lote_etapa: number | null; folha: string | null; etapa: string | null; atividade: string | null }
  valores: ValorSync[]
  motivo: string | null
  frase: string
}

// --- CQ do fluxo (Supervisão › CQ) ---

// Onde a folha está em relação ao CQ, pela passagem de CQ mais recente: ainda não chegou, amostras por avaliar,
// avaliada esperando a decisão, aprovada (seguiu no fluxo) ou reprovada com nova revisão aberta.
export type EstadoCQ = 'antes' | 'em_avaliacao' | 'esperando' | 'aprovada' | 'nova_revisao'

export type PassagemCQ = {
  id_lote_etapa: number
  folha_revisao: string
  etapa: string
  // 1 = 1º CQ do lote, 2 = o CQ depois da primeira nova revisão...
  ordem: number
  situacao: string
  // Decisão do supervisor (D4): aprovada ou reprovada; nula enquanto a passagem está aberta. Sem decisão gravada
  // (concluída à mão ou convertida do DF), o servidor deduz pelo que abriu em seguida.
  decisao: 'aprovada' | 'reprovada' | null
  decidida_em: string | null
  cq: ResultadoPassagemCQ & { planos: ResultadoPlano[] }
}

export type LoteCQ = {
  id_lote: number
  tipo: 'folha' | 'livre'
  nome: string
  estado: EstadoCQ
  // A etapa em que o lote está agora (aberta, ou a última que terminou).
  agora: { folha_revisao: string; etapa: string; situacao: string; responsaveis: string[] } | null
  passagens: PassagemCQ[]
}

export type ElementoFluxoCQ = { elemento: string; amostras: number; avaliadas: number; nao_conformes: number; fracao_critica: number | null; lotes: number; acima: number }

export type CQFluxo = { id_fluxo: number; fluxo: string; tema: string; lotes: LoteCQ[]; elementos: ElementoFluxoCQ[] }
