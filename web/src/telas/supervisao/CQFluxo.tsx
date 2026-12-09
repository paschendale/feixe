import { useState } from 'react'
import { Input } from '@/components/ui/input'
import { Barra, Bloco, Carregando, COR, Colunas, Conteudo, Fichas, Legenda, Segmentado, Selo, Tabela, TituloBloco, Vazio, type Tom } from '@/components/ds'
import type { CQFluxo as Dados, EstadoCQ, FluxoCompleto, LoteCQ, PassagemCQ } from '@/lib/api'
import { contarLotes, diaMes, lista, nomeCurto, num, plural, soFolhas } from '@/lib/formato'
import { href, navegar, useRota } from '@/lib/rotas'
import { useApi } from '@/lib/useApi'
import { cn } from '@/lib/utils'
import { pct } from './PlanosCQ'
import { ChipElemento, ElementoCQ, FAIXA, faixaFolha, RESULTADO, SeloResultado, veredito } from './ResultadoCQ'

// Onde a folha está em relação ao CQ, pela passagem de CQ mais recente. A ordem é a da leitura: o que pede a
// supervisão primeiro (esperando você), depois o que anda (em avaliação, nova revisão), o que passou e o que não chegou.
const ESTADO: Record<EstadoCQ, { rotulo: string; tom: Tom; cor: string }> = {
  esperando: { rotulo: 'Esperando você', tom: 'alerta', cor: COR.alerta },
  em_avaliacao: { rotulo: 'Em avaliação', tom: 'info', cor: COR.comAlguem },
  nova_revisao: { rotulo: 'Em nova revisão', tom: 'perigo', cor: COR.naoConforme },
  aprovada: { rotulo: 'Aprovada', tom: 'sucesso', cor: COR.concluida },
  antes: { rotulo: 'Antes do CQ', tom: 'neutro', cor: COR.vazio },
}
const ORDEM: EstadoCQ[] = ['esperando', 'em_avaliacao', 'nova_revisao', 'aprovada', 'antes']

const ordinal = (n: number) => `${n}º CQ`
const ultima = (l: LoteCQ): PassagemCQ | undefined => l.passagens[l.passagens.length - 1]

// Uma passagem de CQ em uma ficha curta: "1º CQ · Reprovada", "2º CQ · 8 de 20".
function SeloPassagem({ p }: { p: PassagemCQ }) {
  const aberta = p.decisao === null
  const tom: Tom = p.decisao === 'reprovada' ? 'perigo' : p.decisao === 'aprovada' ? 'sucesso' : p.cq.faltam || !p.cq.planos.length ? 'info' : 'alerta'
  const texto = p.decisao === 'reprovada' ? 'nova revisão' : p.decisao === 'aprovada' ? 'aprovada' : !p.cq.planos.length ? 'sem amostras' : p.cq.faltam ? `${num(p.cq.avaliadas)} de ${num(p.cq.amostras)}` : 'avaliado'
  return (
    <Selo tom={tom} title={`${p.folha_revisao} · ${p.etapa}${aberta ? '' : ` · decidido em ${diaMes(p.decidida_em)}`}\n${p.cq.frase}`}>
      {ordinal(p.ordem)} · {texto}
    </Selo>
  )
}

// O que aconteceu e onde a folha está agora, em uma frase.
function Agora({ l }: { l: LoteCQ }) {
  const p = ultima(l)
  const a = l.agora
  const quem = a?.responsaveis.length ? `, com ${lista(a.responsaveis.map(nomeCurto))}` : ''
  if (l.estado === 'esperando')
    return (
      <a className="font-medium text-alerta hover:underline" href={href('supervisao/esperando')}>
        Avaliado: decidir em Esperando você
      </a>
    )
  if (l.estado === 'em_avaliacao')
    return p!.cq.planos.length ? (
      <span className="text-texto-2">
        faltam {plural(p!.cq.faltam, 'amostra', 'amostras')}
        {quem}
      </span>
    ) : (
      <span className="text-texto-2">sem amostras sorteadas: veja {l.tipo === 'folha' ? 'na folha' : 'no lote'} o próximo passo</span>
    )
  if (!p || !a) return <span className="text-muted-foreground">{a ? `${a.folha_revisao} em ${a.etapa}` : 'sem etapa'}</span>
  const decidiu = p.decisao === 'reprovada' ? `Nova revisão em ${diaMes(p.decidida_em)}` : `Aprovada em ${diaMes(p.decidida_em)}`
  return (
    <span className="text-texto-2">
      {decidiu} · <b className="tab font-medium text-foreground">{a.folha_revisao}</b> em {a.etapa}
      {a.situacao === 'pendente' ? ' (a distribuir)' : quem}
    </span>
  )
}

// O resultado por elemento no fluxo: não conformes sobre as avaliadas, contra a fração crítica, e quantas folhas
// passaram do aceito. Conta a passagem de CQ mais recente de cada folha.
function Elementos({ d }: { d: Dados }) {
  if (!d.elementos.length) return null
  return (
    <Bloco className="gap-3">
      <TituloBloco titulo="Por elemento" sub="na passagem de CQ mais recente de cada folha, avaliada ou não" />
      <Tabela solta densa fixa>
        <Colunas larguras={[undefined, 130, 150, 260, 170]} />
        <thead>
          <tr>
            <th>Elemento</th>
            <th className="text-right">Avaliadas</th>
            <th className="text-right">Não conformes</th>
            <th>Nível de conformidade</th>
            <th className="text-right">Passaram do aceito</th>
          </tr>
        </thead>
        <tbody className="tab">
          {d.elementos.map((e) => {
            const obs = e.avaliadas ? (100 * e.nao_conformes) / e.avaliadas : null
            const acima = obs != null && e.fracao_critica != null && obs > e.fracao_critica
            const escala = Math.max(10, (e.fracao_critica ?? 0) * 2, (obs ?? 0) * 1.25)
            return (
              <tr key={e.elemento}>
                <td className="font-medium">{e.elemento}</td>
                <td className="text-right">
                  {num(e.avaliadas)} <span className="text-muted-foreground">de {num(e.amostras)}</span>
                </td>
                <td className={cn('text-right', e.nao_conformes > 0 && 'font-medium')}>{num(e.nao_conformes)}</td>
                <td>
                  <div className="flex items-center gap-2.5">
                    <div className="relative flex-1">
                      <Barra altura={6} total={escala} partes={[{ valor: obs ?? 0, cor: acima ? COR.naoConforme : COR.concluida, rotulo: 'observado' }]} />
                      {e.fracao_critica != null && <span aria-hidden className="absolute -top-1 h-[14px] w-0.5 rounded bg-foreground/60" style={{ left: `${(100 * e.fracao_critica) / escala}%` }} title={`fração crítica ${pct(e.fracao_critica)}`} />}
                    </div>
                    <span className={cn('w-[104px] text-nota', acima ? 'font-medium text-alerta' : 'text-texto-2')}>
                      {obs == null ? '—' : pct(Math.round(obs * 10) / 10)} <span className="text-muted-foreground">/ {pct(e.fracao_critica)}</span>
                    </span>
                  </div>
                </td>
                <td className={cn('text-right', e.acima > 0 && 'font-medium text-perigo')}>
                  {num(e.acima)} <span className="font-normal text-muted-foreground">de {plural(e.lotes, 'folha', 'folhas')}</span>
                </td>
              </tr>
            )
          })}
        </tbody>
      </Tabela>
      <span className="text-rodape text-muted-foreground">O traço na barra é a fração crítica do elemento. Passou do aceito: mais não conformes do que o Ac do plano da folha.</span>
    </Bloco>
  )
}

function Linha({ l }: { l: LoteCQ }) {
  const [aberto, setAberto] = useState(false)
  const p = ultima(l)
  const faixa = p ? faixaFolha(p.cq.planos) : null
  return (
    <li className="border-t border-linha py-2.5 first:border-0">
      <div className="grid grid-cols-[72px_150px_minmax(0,1fr)_minmax(0,250px)_auto] items-center gap-3">
        <a className="tab font-semibold hover:underline" href={href(`supervisao/folhas/${l.id_lote}`, { grupo: 'todas' })}>
          {l.nome}
        </a>
        <span className="flex flex-col items-start gap-1">
          {l.passagens.length ? l.passagens.map((x) => <SeloPassagem key={x.id_lote_etapa} p={x} />) : <Selo>{ESTADO.antes.rotulo}</Selo>}
        </span>
        <span className="flex min-w-0 flex-col gap-1">
          <span className="grid min-w-0 grid-cols-[repeat(auto-fill,minmax(104px,1fr))] gap-1.5">{p?.cq.planos.map((x) => <ChipElemento key={x.id} p={x} />)}</span>
          {p && <span className={cn('text-rodape font-medium', faixa ? FAIXA[faixa].texto : 'text-muted-foreground')}>{veredito(p.cq.planos)}</span>}
        </span>
        <span className="text-nota">
          <Agora l={l} />
        </span>
        {p ? (
          <button className="px-1 text-nota font-medium text-primary hover:underline" aria-expanded={aberto} onClick={() => setAberto(!aberto)}>
            {aberto ? 'Fechar' : 'Ver detalhe'}
          </button>
        ) : (
          <span />
        )}
      </div>
      {aberto && (
        <div className="mt-2.5 flex flex-col gap-4 rounded-xl bg-preenchimento-2 p-3">
          {[...l.passagens].reverse().map((x) => (
            <div key={x.id_lote_etapa} className="flex flex-col gap-2.5">
              <div className="flex flex-wrap items-center gap-2 text-nota">
                <b className="tab">{x.folha_revisao}</b>
                <span className="text-muted-foreground">{ordinal(x.ordem)}</span>
                <SeloResultado resultado={x.cq.resultado} />
                <span className="text-muted-foreground">
                  {x.decisao === 'reprovada' ? `decidido em ${diaMes(x.decidida_em)}: nova revisão` : x.decisao === 'aprovada' ? `decidido em ${diaMes(x.decidida_em)}: aprovada` : x.cq.faltam ? `${num(x.cq.avaliadas)} de ${num(x.cq.amostras)} amostras avaliadas` : 'esperando a sua decisão'}
                </span>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                {x.cq.planos.map((pl) => (
                  <ElementoCQ key={pl.id} p={pl} compacto />
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </li>
  )
}

// Supervisão › CQ: o CQ de um fluxo inteiro, folha por folha, mesmo depois da decisão. Esperando você mostra só o que
// espera decisão; aqui ficam também as folhas em avaliação, as que voltaram para revisão e as aprovadas.
export default function CQFluxo() {
  const rota = useRota()
  const { dados: fluxos, erro: erroFluxos } = useApi<{ itens: FluxoCompleto[] }>('/api/fluxos/completos', ['fluxo'])
  const comCQ = (fluxos?.itens ?? []).filter((f) => f.etapas.some((e) => e.fase === 'cq'))
  const escolhido = Number(rota.partes[1]) || comCQ.find((f) => f.ativo)?.id || comCQ[0]?.id
  const { dados, erro } = useApi<Dados>(escolhido ? `/api/fluxos/${escolhido}/cq` : null, ['lote', 'carga', 'cq'], { manterAnterior: true })
  const [filtro, setFiltro] = useState<EstadoCQ | 'todas'>('todas')
  const [busca, setBusca] = useState('')

  if (!fluxos)
    return (
      <Conteudo>
        <Carregando erro={erroFluxos} />
      </Conteudo>
    )
  if (!comCQ.length)
    return (
      <Conteudo>
        <Bloco>
          <Vazio>Nenhum fluxo da unidade tem etapa de CQ.</Vazio>
        </Bloco>
      </Conteudo>
    )
  const lotes = dados?.lotes ?? []
  const conta = Object.fromEntries(ORDEM.map((e) => [e, lotes.filter((l) => l.estado === e).length])) as Record<EstadoCQ, number>
  const itens = lotes
    .filter((l) => (filtro === 'todas' || l.estado === filtro) && (!busca || l.nome.toLowerCase().includes(busca.toLowerCase())))
    .sort((a, b) => ORDEM.indexOf(a.estado) - ORDEM.indexOf(b.estado) || a.nome.localeCompare(b.nome))
  const termo = soFolhas(lotes) ? 'folhas' : 'lotes'
  return (
    <Conteudo largura={1240}>
      <Fichas
        rotulo="Fluxos com CQ"
        fichas={comCQ.map((f) => ({ id: String(f.id), rotulo: f.nome, contagem: f.lotes }))}
        ativa={String(escolhido)}
        escolher={(id) => navegar(`supervisao/cq/${id}`)}
      />
      {!dados ? (
        <Carregando erro={erro} />
      ) : (
        <>
          <Bloco className="gap-3">
            <TituloBloco titulo={`${dados.fluxo}`} sub={`${contarLotes(lotes)} no fluxo · onde ${soFolhas(lotes) ? 'cada uma está' : 'cada um está'} em relação ao CQ`} />
            <Barra altura={10} total={lotes.length} partes={ORDEM.map((e) => ({ valor: conta[e], cor: ESTADO[e].cor, rotulo: ESTADO[e].rotulo }))} />
            <Legenda itens={ORDEM.filter((e) => conta[e]).map((e) => ({ cor: ESTADO[e].cor, rotulo: `${ESTADO[e].rotulo} ${num(conta[e])}` }))} />
          </Bloco>
          <Elementos d={dados} />
          <Bloco className="gap-3">
            <div className="flex flex-wrap items-center gap-3">
              <Segmentado
                rotulo="Filtrar pelo estado no CQ"
                ativa={filtro}
                escolher={setFiltro}
                opcoes={[{ id: 'todas' as const, rotulo: 'Todas', contagem: num(lotes.length) }, ...ORDEM.filter((e) => conta[e]).map((e) => ({ id: e, rotulo: ESTADO[e].rotulo, contagem: num(conta[e]) }))]}
              />
              <Input className="ml-auto w-[200px]" placeholder={`Buscar ${termo === 'folhas' ? 'folha' : 'lote'}`} value={busca} onChange={(e) => setBusca(e.target.value)} />
            </div>
            <div className="grid grid-cols-[72px_150px_minmax(0,1fr)_minmax(0,250px)_auto] gap-3 text-rodape font-medium text-muted-foreground">
              <span>{termo === 'folhas' ? 'Folha' : 'Lote'}</span>
              <span>Passagens de CQ</span>
              <span>Elementos na última passagem (não conformes · aceita até)</span>
              <span>Decisão e onde está agora</span>
              <span />
            </div>
            <ul className="flex flex-col">
              {itens.map((l) => (
                <Linha key={l.id_lote} l={l} />
              ))}
            </ul>
            {!itens.length && <Vazio>Nenhum{termo === 'folhas' ? 'a folha' : ' lote'} com esse filtro.</Vazio>}
            <span className="text-rodape text-muted-foreground">
              {RESULTADO.reprovado.rotulo} no CQ e decidida a nova revisão, a folha volta para a revisão e depois passa por outro CQ (2º CQ). O histórico de cada passagem fica no detalhe.
            </span>
          </Bloco>
        </>
      )}
    </Conteudo>
  )
}
