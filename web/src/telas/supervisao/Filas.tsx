import { type ReactNode, useEffect, useMemo, useState } from 'react'
import { ChevronsDown, ChevronsUp, ArrowDown, ArrowUp, ExternalLink, MoreHorizontal, Plus, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Bloco, Carregando, Conteudo, NomePessoa, Segmentado, Selo } from '@/components/ds'
import type { Filas as TFilas, ItemFila, Pessoa, PorElemento } from '@/lib/api'
import { useAvisar } from '@/lib/avisos'
import { dataHora, nomeCurto, num, plural } from '@/lib/formato'
import { href, useRota } from '@/lib/rotas'
import { useSessao } from '@/lib/sessao'
import { enviar, useApi } from '@/lib/useApi'
import { cn } from '@/lib/utils'
import { usePainel } from '../inicio/ResumoSupervisao'

type Candidata = { id_lote_etapa: number; id_lote: number; tipo: string; folha: string; tema: string; etapa: string; trilha: string; trilha_rotulo: string; a_atribuir: number }
type Trilha = { id: string; rotulo: string }
// Lote que a pessoa tem agora numa atividade: abre a fila dela, antes do 1º da fila.
type Atual = { id_lote: number; folha: string; sub: string; pendentes: number; elementos: PorElemento[] }

const VISIVEIS = 5
// No CQ conta-se amostra; na produção, carga.
const unidade = (trilha: string, n: number) => (ehCq(trilha) ? plural(n, 'amostra', 'amostras') : plural(n, 'carga', 'cargas'))
// Amostras de uma folha de CQ por elemento ("Localidade 30 · Nome 18"); sem elementos, o texto de antes.
function PorElementos({ elementos, senao }: { elementos?: PorElemento[]; senao: ReactNode }) {
  if (!elementos?.length) return <>{senao}</>
  return (
    <>
      {elementos.map((e, i) => (
        <span key={e.elemento}>
          {i > 0 && ' · '}
          {e.elemento} <span className="text-foreground tab">{num(e.pendentes)}</span>
        </span>
      ))}
    </>
  )
}
const ehCq = (trilha: string) => trilha.startsWith('cq-')
// Grupo do painel → trilha da fila: o CQ de um tema já é `cq-<id_tema>`; toda atividade de produção cai na produção.
const trilhaDo = (chave: string) => (ehCq(chave) ? chave : 'producao')
// Perfis do SGBC por projeto ("proj:S,proj:O"): quem tem V ou S faz CQ; quem tem O, S ou V (S ⊃ V ⊃ O) faz produção.
const codigos = (perfis: string) => perfis.split(',').map((x) => x.trim().split(':').pop() ?? '')
const fazCq = (p: Pessoa) => codigos(p.perfis).some((c) => c === 'V' || c === 'S')
// Só avalia: V sem O nem S. O Pôr na fila dela abre no CQ, não na produção.
const soAvalia = (p: Pessoa) => codigos(p.perfis).includes('V') && !codigos(p.perfis).some((c) => c === 'O' || c === 'S')

// Supervisão › Filas (B8, D-106, D-210): a fila de lotes de cada pessoa, uma por atividade (a produção junta, o CQ por
// tema). Quem conclui a última carga pendente numa atividade recebe o primeiro lote da fila dela.
export default function Filas() {
  const avisar = useAvisar()
  const { eu } = useSessao()
  const { painel, lotes } = usePainel()
  const { dados: filas, erro, recarregar } = useApi<TFilas>('/api/filas', ['fila', 'lote', 'carga'])
  const { dados: equipe } = useApi<{ itens: Pessoa[] }>('/api/equipe', ['carga', 'fila', 'equipe'])
  const [ocupado, setOcupado] = useState(false)
  const [vista, setVista] = useState<'pessoa' | 'atividade'>('pessoa')
  const [abertas, setAbertas] = useState<Set<string>>(new Set())
  const [dialogo, setDialogo] = useState<{ pessoa: Pessoa; trilha?: string } | null>(null)
  const rota = useRota()
  const pedida = rota.query.get('pessoa')

  const base = useMemo(() => {
    if (!filas || !equipe || !painel.dados || !lotes.dados) return null
    const p = painel.dados
    const aAtribuir = new Map(p.lotes.map((l) => [l.id_lote, l.a_atribuir]))
    const naFila = new Set(filas.itens.map((i) => i.id_lote_etapa))
    const candidatas: Candidata[] = lotes.dados.itens
      .filter((l) => ['pendente', 'em_andamento'].includes(l.situacao ?? '') && l.id_lote_etapa_atual && !naFila.has(l.id_lote_etapa_atual) && (aAtribuir.get(l.id) ?? 0) > 0)
      .map((l) => {
        const cq = l.fase === 'cq'
        return { id_lote_etapa: l.id_lote_etapa_atual!, id_lote: l.id, tipo: l.tipo, folha: l.folha_revisao, tema: l.tema, etapa: l.etapa ?? '', trilha: cq ? `cq-${l.id_tema}` : 'producao', trilha_rotulo: cq ? `CQ · ${l.tema}` : 'Produção', a_atribuir: aAtribuir.get(l.id) ?? 0 }
      })
    // Trilhas que existem hoje: as das filas e as dos lotes que podem entrar nelas. Produção primeiro, CQ por tema.
    const trilhas = new Map<string, string>()
    const temaDe = new Map(p.grupos.map((g) => [g.chave, g.tema]))
    const atuais = p.pessoas.flatMap((x) => x.grupos.map((chave) => ({ chave }))).map((a) => [trilhaDo(a.chave), ehCq(a.chave) ? `CQ · ${temaDe.get(a.chave) ?? ''}` : 'Produção'])
    for (const t of [...atuais, ...filas.itens.map((i) => [i.trilha, i.trilha_rotulo]), ...candidatas.map((c) => [c.trilha, c.trilha_rotulo])]) trilhas.set(t[0], t[1])
    const ordemTrilhas: Trilha[] = [...trilhas].map(([id, rotulo]) => ({ id, rotulo })).sort((a, b) => Number(ehCq(a.id)) - Number(ehCq(b.id)) || a.rotulo.localeCompare(b.rotulo))
    return { p, candidatas, trilhas: ordemTrilhas, naFila }
  }, [filas, equipe, painel.dados, lotes.dados])

  // `?pessoa=<conta>` (o "Pôr na fila…" da Equipe): abre o Pôr na fila dela, na primeira atividade com lotes (quem só
  // avalia, no primeiro CQ), e tira o parâmetro do endereço para não reabrir ao recarregar.
  useEffect(() => {
    if (!pedida || !base || !equipe) return
    const pessoa = equipe.itens.find((x) => x.conta === pedida)
    if (pessoa) {
      const comLotes = base.trilhas.filter((t) => (!ehCq(t.id) || fazCq(pessoa)) && base.candidatas.some((c) => c.trilha === t.id))
      const trilha = (soAvalia(pessoa) ? comLotes.find((t) => ehCq(t.id)) : undefined) ?? comLotes[0]
      setDialogo({ pessoa, trilha: trilha?.id })
    }
    window.history.replaceState(null, '', href('supervisao/filas'))
    window.dispatchEvent(new HashChangeEvent('hashchange'))
  }, [pedida, base, equipe])

  if (!filas || !equipe || !base)
    return (
      <Conteudo>
        <Carregando erro={erro ?? painel.erro ?? lotes.erro} />
      </Conteudo>
    )

  const { p, candidatas, trilhas } = base
  const lote = (id: number) => lotes.dados!.itens.find((l) => l.id === id)
  const doPainel = new Map(p.pessoas.map((x) => [x.conta, x]))
  const filaDe = (conta: string, trilha?: string) => filas.itens.filter((i) => i.responsavel === conta && (!trilha || i.trilha === trilha))
  const atuaisDe = (conta: string, trilha?: string): Atual[] =>
    (doPainel.get(conta)?.por_lote ?? [])
      .filter((a) => a.pendentes && (!trilha || trilhaDo(a.chave) === trilha))
      .map((a) => {
        const l = lote(a.id_lote)
        return { id_lote: a.id_lote, folha: l?.folha_revisao ?? `#${a.id_lote}`, sub: ehCq(a.chave) ? (l?.etapa ?? '') : [l?.tema, l?.etapa].filter(Boolean).join(' · '), pendentes: a.pendentes, elementos: a.elementos ?? [] }
      })
  // Pendentes da pessoa numa trilha, pelo total de cada atividade (vale com ou sem `por_lote`).
  const agoraNa = (conta: string, trilha: string) => Object.entries(doPainel.get(conta)?.por_grupo ?? {}).filter(([c]) => trilhaDo(c) === trilha).reduce((s, [, n]) => s + n, 0)
  // As atividades de cada pessoa: as que ela tem agora e as que têm fila, cada uma na sua caixa.
  const trilhasDe = (conta: string) => trilhas.map((t) => ({ ...t, itens: filaDe(conta, t.id), atuais: atuaisDe(conta, t.id) })).filter((t) => t.itens.length || t.atuais.length)
  const podeNa = (x: Pessoa, trilha: string) => !ehCq(trilha) || fazCq(x)
  const porNome = (a: Pessoa, b: Pessoa) => a.nome.localeCompare(b.nome)

  const paradas = equipe.itens.filter((x) => !x.pendentes && !filaDe(x.conta).length).sort(porNome)
  // Um cartão para cada pessoa com carga ou com fila, em ordem alfabética; quem está sem as duas fica na faixa do topo.
  const cartoes = equipe.itens.filter((x) => x.pendentes || filaDe(x.conta).length).sort(porNome)
  const pulados = filas.itens.filter((i) => !i.a_atribuir)

  async function rodar(fn: () => Promise<unknown>, ok?: (r: unknown) => string | null) {
    setOcupado(true)
    try {
      const r = await fn()
      const msg = ok?.(r)
      if (msg) avisar(msg)
    } catch (e) {
      avisar((e as Error).message, 'erro')
    } finally {
      setOcupado(false)
      recarregar()
    }
  }

  // `fila` é uma trilha: a nova ordem vale só entre os lotes dela.
  const reordenar = (fila: ItemFila[], de: number, para: number) => {
    const ids = fila.map((x) => x.id)
    const [id] = ids.splice(de, 1)
    ids.splice(para, 0, id)
    return rodar(() => enviar('/api/filas/ordem', { responsavel: fila[0].responsavel, ids }, 'PUT'))
  }
  const tirar = (item: ItemFila) => rodar(() => enviar(`/api/filas/${item.id}`, undefined, 'DELETE'), () => `${item.folha_revisao} saiu da fila.`)

  // Vários lotes de uma vez, na ordem em que foram marcados: o primeiro pode ser atribuído na hora (quem está sem carga).
  const adicionar = (pessoa: Pessoa, escolhidas: Candidata[]) =>
    rodar(async () => {
      const recebidas: string[] = []
      const foraSub = new Set<string>()
      for (const c of escolhidas) {
        const r = await enviar<{ atribuida: { folha_revisao: string; atribuidas: number } | null; fora_da_sub_equipe: string | null }>('/api/filas', { responsavel: pessoa.conta, id_lote_etapa: c.id_lote_etapa })
        if (r.atribuida) recebidas.push(`${r.atribuida.folha_revisao} (${num(r.atribuida.atribuidas)} cargas)`)
        if (r.fora_da_sub_equipe) foraSub.add(r.fora_da_sub_equipe)
      }
      const quem = nomeCurto(pessoa.nome)
      const fila = escolhidas.length - recebidas.length
      return [
        recebidas.length ? `${quem} recebeu ${recebidas.join(', ')}.` : '',
        fila ? `${plural(fila, 'lote entrou', 'lotes entraram')} na fila de ${quem}.` : '',
        foraSub.size ? `${quem} não é da sub-equipe ${[...foraSub].join(', ')}.` : '',
      ].filter(Boolean).join(' ')
    }, (r) => r as string)

  // Uma caixa por atividade: o lote que a pessoa tem agora é o 1, e a fila segue dele (2, 3…).
  const caixaTrilha = (x: Pessoa, t: Trilha & { itens: ItemFila[]; atuais: Atual[] }) => {
    const chave = `${x.conta}|${t.id}`
    const todas = abertas.has(chave)
    const total = t.atuais.length + t.itens.length
    const limite = todas ? total : VISIVEIS
    const atuaisVistos = t.atuais.slice(0, limite)
    const filaVista = t.itens.slice(0, Math.max(0, limite - t.atuais.length))
    const escondidos = total - atuaisVistos.length - filaVista.length
    const cargasEscondidas = [...t.atuais.slice(limite).map((a) => a.pendentes), ...t.itens.slice(Math.max(0, limite - t.atuais.length)).map((i) => i.a_atribuir)].reduce((s, n) => s + n, 0)
    const porDepois = podeNa(x, t.id) && candidatas.some((c) => c.trilha === t.id) ? () => setDialogo({ pessoa: x, trilha: t.id }) : undefined
    return (
      <section key={t.id} className="flex min-w-0 flex-col gap-0.5 rounded-xl border border-border p-2">
        <div className="flex items-baseline justify-between gap-2 px-1.5 pb-1.5">
          <span className="text-rodape font-semibold tracking-wide text-texto-2 uppercase">{t.rotulo}</span>
          <span className="text-rodape whitespace-nowrap text-muted-foreground tab">
            {plural(total, 'lote', 'lotes')} · {unidade(t.id, agoraNa(x.conta, t.id) + t.itens.reduce((s, i) => s + i.a_atribuir, 0))}
          </span>
        </div>
        {atuaisVistos.map((a, i) => (
          <LinhaAtual key={a.id_lote} atual={a} n={i + 1} ocupado={ocupado} porDepois={porDepois} />
        ))}
        {filaVista.map((item, i) => (
          <LinhaFila key={item.id} item={item} i={i} n={t.atuais.length + i + 1} fila={t.itens} ocupado={ocupado} reordenar={reordenar} tirar={tirar} />
        ))}
        {total > VISIVEIS && (
          <button
            type="button"
            className="px-1.5 pt-1.5 text-left text-nota text-primary hover:underline"
            onClick={() => setAbertas((s) => { const n = new Set(s); if (n.has(chave)) n.delete(chave); else n.add(chave); return n })}
          >
            {todas ? 'Mostrar só os próximos' : `Mais ${plural(escondidos, 'lote', 'lotes')} · ${unidade(t.id, cargasEscondidas)}`}
          </button>
        )}
        {!t.itens.length && (
          <button
            type="button"
            disabled={ocupado || !porDepois}
            onClick={porDepois}
            className="mt-0.5 flex h-[34px] items-center gap-2 rounded-md border border-dashed border-muted-foreground/35 px-2.5 text-nota text-muted-foreground enabled:hover:border-primary enabled:hover:text-primary"
          >
            Fila vazia
          </button>
        )}
      </section>
    )
  }

  return (
    <Conteudo>
      <p className="text-corpo text-texto-2">
        Quem acaba as cargas de uma atividade recebe o primeiro lote da fila dela.{' '}
        <Popover>
          <PopoverTrigger className="text-primary hover:underline">Como a fila anda</PopoverTrigger>
          <PopoverContent align="start" className="w-[420px] text-nota text-texto-2">
            <p>A produção é uma fila só, com lotes de temas diferentes, para ninguém ter duas folhas de produção abertas ao mesmo tempo. O CQ tem uma fila por tema, e cada fila anda sem esperar as outras.</p>
            <p>Na lista para pôr na fila entram os lotes com etapa aberta e cargas a atribuir que não estão na fila de ninguém. Um lote sem nada a atribuir (alguém pegou as cargas) é pulado e fica marcado para você tirar. Desfazer uma conclusão não desfaz a atribuição.</p>
          </PopoverContent>
        </Popover>
      </p>

      {(paradas.length > 0 || pulados.length > 0) && (
        <section aria-label="Precisa de você" className="flex flex-col gap-3 rounded-2xl bg-alerta-suave px-4 py-3.5">
          {paradas.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <b className="min-w-[230px] text-nota font-semibold text-alerta">{plural(paradas.length, 'pessoa', 'pessoas')} sem carga e sem fila</b>
              {paradas.map((x) => (
                <button key={x.conta} type="button" disabled={ocupado} onClick={() => setDialogo({ pessoa: x })} className="inline-flex h-7 items-center gap-1.5 rounded-full border border-border bg-card px-3 text-nota hover:border-primary">
                  <NomePessoa nome={x.nome} conta={x.conta} />
                  {x.conta === eu?.conta && ' (você)'}
                  <span className="font-semibold text-primary">+ fila</span>
                </button>
              ))}
            </div>
          )}
          {pulados.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <b className="min-w-[230px] text-nota font-semibold text-alerta">{plural(pulados.length, 'lote', 'lotes')} na fila sem nada a atribuir</b>
              {pulados.map((i) => (
                <span key={i.id} className="inline-flex h-7 items-center gap-2 rounded-full border border-border bg-card pr-1 pl-3 text-nota">
                  {i.folha_revisao} · {i.trilha_rotulo}, na fila de <NomePessoa nome={i.nome} conta={i.responsavel} />
                  <Button variant="ghost" size="icon-sm" disabled={ocupado} onClick={() => tirar(i)} aria-label={`Tirar ${i.folha_revisao} da fila`}>
                    <X className="size-3.5" />
                  </Button>
                </span>
              ))}
            </div>
          )}
        </section>
      )}

      <div className="flex flex-wrap items-start gap-5">
        <div className="flex min-w-0 flex-[999_1_560px] flex-col gap-3.5">
          <div className="flex flex-wrap items-center justify-end gap-2.5">
            <Segmentado rotulo="Agrupar" opcoes={[{ id: 'pessoa', rotulo: 'Por pessoa' }, { id: 'atividade', rotulo: 'Por atividade' }]} ativa={vista} escolher={setVista} />
          </div>

          {vista === 'pessoa' ? (
            <>
              {cartoes.map((x) => {
                const suas = trilhasDe(x.conta)
                return (
                  <Bloco key={x.conta} className="gap-3.5">
                    <div className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-baseline gap-x-4">
                      <h2 className="text-titulo-3 font-semibold whitespace-nowrap">
                        <NomePessoa nome={x.nome} conta={x.conta} />
                        {x.conta === eu?.conta ? ' (você)' : ''}
                      </h2>
                      <span>{!x.pendentes && <Selo tom="alerta">sem carga</Selo>}</span>
                      <Button className="self-center" variant="tinted" size="sm" disabled={ocupado || !candidatas.length} onClick={() => setDialogo({ pessoa: x })}>
                        + Pôr na fila
                      </Button>
                    </div>
                    {suas.length ? (
                      <div className="flex flex-col gap-3">{suas.map((t) => caixaTrilha(x, t))}</div>
                    ) : (
                      <div className="flex h-11 items-center rounded-xl border border-dashed border-muted-foreground/35 px-3.5 text-nota text-muted-foreground">Fila vazia</div>
                    )}
                  </Bloco>
                )
              })}
              {!cartoes.length && <p className="text-nota text-muted-foreground">Ninguém tem carga nem fila agora.</p>}
            </>
          ) : (
            <div className="grid grid-cols-[repeat(auto-fit,minmax(300px,1fr))] items-start gap-4">
              {trilhas.map((t) => {
                const aqui = (x: Pessoa) => filaDe(x.conta, t.id).length > 0 || atuaisDe(x.conta, t.id).length > 0
                const comItens = equipe.itens.filter(aqui).sort(porNome)
                const livres = equipe.itens.filter((x) => podeNa(x, t.id) && !aqui(x) && !x.pendentes).sort(porNome)
                const outras = equipe.itens.filter((x) => podeNa(x, t.id) && !aqui(x) && x.pendentes).length
                const nLotes = filas.itens.filter((i) => i.trilha === t.id).length
                const disponiveis = candidatas.filter((c) => c.trilha === t.id).length
                return (
                  <Bloco key={t.id} className="gap-3">
                    <div className="flex flex-col gap-0.5 border-b border-border pb-2.5">
                      <span className="text-nota font-semibold tracking-wide text-texto-2 uppercase">{t.rotulo}</span>
                      <span className="text-rodape text-muted-foreground">
                        {ehCq(t.id) ? '' : 'temas misturados · '}
                        {plural(nLotes, 'lote', 'lotes')} na fila · {plural(disponiveis, 'disponível', 'disponíveis')}
                      </span>
                    </div>
                    {comItens.map((x) => {
                      const its = filaDe(x.conta, t.id)
                      const ag = atuaisDe(x.conta, t.id)
                      return (
                        <div key={x.conta} className="flex flex-col gap-1">
                          <div className="flex justify-between gap-2 text-nota font-semibold">
                            <NomePessoa nome={x.nome} conta={x.conta} />
                            <span className="font-normal text-muted-foreground">{its.length ? plural(its.length, 'lote na fila', 'lotes na fila') : 'fila vazia'}</span>
                          </div>
                          <div className="flex flex-wrap gap-1">
                            {ag.map((a) => (
                              <a key={a.id_lote} href={href(`supervisao/folhas/${a.id_lote}`, { grupo: 'todas' })} className="inline-flex h-6 items-center gap-1 rounded-md bg-primary px-2 text-rodape font-semibold text-primary-foreground tab">
                                {a.folha} <span className="font-normal opacity-80">{num(a.pendentes)}</span>
                              </a>
                            ))}
                            {its.slice(0, 4).map((i) => (
                              <span key={i.id} className={cn('inline-flex h-6 items-center gap-1 rounded-md px-2 text-rodape font-semibold tab', i.a_atribuir ? 'bg-primary-suave text-primary' : 'bg-alerta-suave text-alerta')}>
                                {i.folha_revisao} <span className="font-normal text-texto-2">{ehCq(t.id) ? '' : `${i.tema.replace('Área Densamente Edificada', 'ADE')} · `}{i.a_atribuir ? num(i.a_atribuir) : 'nada a atribuir'}</span>
                              </span>
                            ))}
                            {its.length > 4 && <span className="inline-flex h-6 items-center rounded-md bg-preenchimento px-2 text-rodape text-texto-2">+{its.length - 4}</span>}
                          </div>
                        </div>
                      )
                    })}
                    {livres.map((x) => (
                      <div key={x.conta} className="flex items-center justify-between gap-2 text-nota">
                        <span className="font-semibold"><NomePessoa nome={x.nome} conta={x.conta} /></span>
                        <button type="button" className="rounded-md border border-dashed border-primary/40 px-2 py-0.5 text-rodape text-primary" disabled={ocupado || !disponiveis} onClick={() => setDialogo({ pessoa: x, trilha: t.id })}>
                          sem carga · + fila
                        </button>
                      </div>
                    ))}
                    {outras > 0 && <span className="text-rodape text-muted-foreground">{plural(outras, 'pessoa ocupada', 'pessoas ocupadas')} sem fila aqui</span>}
                  </Bloco>
                )
              })}
            </div>
          )}
        </div>

        <aside className="flex max-w-[320px] min-w-0 flex-[1_1_280px] flex-col gap-2.5 rounded-2xl border border-border bg-card p-4">
          <h2 className="text-corpo font-semibold">Atribuídas pela fila · 7 dias</h2>
          {filas.recentes.length ? (
            <ol className="flex flex-col gap-2.5 text-nota">
              {filas.recentes.map((r) => (
                <li key={r.id}>
                  <div>
                    <b className="tab">{r.folha_revisao}</b> para <NomePessoa nome={r.nome} conta={r.responsavel} />
                  </div>
                  <div className="text-rodape text-muted-foreground">
                    {dataHora(r.atribuida_em)} · {num(r.atribuidas)} cargas
                  </div>
                </li>
              ))}
            </ol>
          ) : (
            <p className="text-nota text-muted-foreground">Nada atribuído pela fila nos últimos 7 dias.</p>
          )}
        </aside>
      </div>

      {dialogo && (
        <PorNaFila
          pessoa={dialogo.pessoa}
          trilhaInicial={dialogo.trilha}
          trilhas={trilhas.filter((t) => podeNa(dialogo.pessoa, t.id) && candidatas.some((c) => c.trilha === t.id))}
          candidatas={candidatas}
          livreEm={(t) => !agoraNa(dialogo.pessoa.conta, t) && !filaDe(dialogo.pessoa.conta, t).length}
          fechar={() => setDialogo(null)}
          confirmar={(cs) => {
            setDialogo(null)
            adicionar(dialogo.pessoa, cs)
          }}
        />
      )}
    </Conteudo>
  )
}

// O lote que a pessoa tem agora: a mesma linha das da fila, na posição 1. Não se reordena (as cargas já são dela); o menu
// leva ao lote (onde se atribui e desatribui) e a pôr lotes depois dele.
function LinhaAtual({ atual, n, ocupado, porDepois }: { atual: Atual; n: number; ocupado: boolean; porDepois?: () => void }) {
  const url = href(`supervisao/folhas/${atual.id_lote}`, { grupo: 'todas' })
  return (
    <div className="grid h-[34px] grid-cols-[22px_64px_minmax(0,1fr)_52px_28px] items-center gap-2 rounded-md pr-0.5 pl-1 text-nota hover:bg-preenchimento-2">
      <span className="grid size-5 place-items-center rounded-full bg-primary-suave text-rodape font-semibold text-primary tab">{n}</span>
      <a href={url} className="font-semibold text-primary tab hover:underline">
        {atual.folha}
      </a>
      <span className="truncate text-muted-foreground" title={atual.elementos.length ? atual.elementos.map((e) => `${e.elemento} ${e.pendentes}`).join(' · ') : atual.sub}>
        <PorElementos elementos={atual.elementos} senao={atual.sub} />
      </span>
      <span className="text-right tab">{num(atual.pendentes)}</span>
      <Popover>
        <PopoverTrigger className="grid size-7 place-items-center rounded-md text-muted-foreground hover:bg-preenchimento hover:text-foreground" aria-label={`Ações de ${atual.folha}`}>
          <MoreHorizontal className="size-4" />
        </PopoverTrigger>
        <PopoverContent className="w-56 gap-0.5 p-1.5">
          <a href={url} className="flex h-8 items-center gap-2 rounded-md px-2 text-nota hover:bg-preenchimento">
            <ExternalLink className="size-4" />
            Abrir o lote
          </a>
          <button type="button" disabled={ocupado || !porDepois} onClick={porDepois} className="flex h-8 items-center gap-2 rounded-md px-2 text-left text-nota hover:bg-preenchimento disabled:opacity-40">
            <Plus className="size-4" />
            Pôr lotes depois deste
          </button>
        </PopoverContent>
      </Popover>
    </div>
  )
}

function LinhaFila({ item, i, n, fila, ocupado, reordenar, tirar }: { item: ItemFila; i: number; n: number; fila: ItemFila[]; ocupado: boolean; reordenar: (f: ItemFila[], de: number, para: number) => void; tirar: (i: ItemFila) => void }) {
  const ultimo = fila.length - 1
  const acao = (rotulo: string, icone: ReactNode, fn: () => void, off = false) => (
    <button type="button" disabled={ocupado || off} onClick={fn} className="flex h-8 items-center gap-2 rounded-md px-2 text-left text-nota hover:bg-preenchimento disabled:opacity-40">
      {icone}
      {rotulo}
    </button>
  )
  return (
    <div className={cn('grid h-[34px] grid-cols-[22px_64px_minmax(0,1fr)_52px_28px] items-center gap-2 rounded-md pr-0.5 pl-1 text-nota hover:bg-preenchimento-2', !item.a_atribuir && 'bg-alerta-suave')}>
      <span className="grid size-5 place-items-center rounded-full bg-primary-suave text-rodape font-semibold text-primary tab">{n}</span>
      <a href={href(`supervisao/folhas/${item.id_lote}`, { grupo: 'todas' })} className="font-semibold text-primary tab hover:underline">
        {item.folha_revisao}
      </a>
      <span className={cn('truncate', item.a_atribuir ? 'text-muted-foreground' : 'font-semibold text-alerta')} title={`${item.tema} · ${item.etapa}`}>
        {!item.a_atribuir ? 'nada a atribuir: será pulado' : ehCq(item.trilha) ? <PorElementos elementos={item.elementos} senao={item.etapa} /> : `${item.tema} · ${item.etapa}`}
      </span>
      <span className={cn('text-right tab', !item.a_atribuir && 'text-alerta')}>{num(item.a_atribuir)}</span>
      <Popover>
        <PopoverTrigger className="grid size-7 place-items-center rounded-md text-muted-foreground hover:bg-preenchimento hover:text-foreground" aria-label={`Ações de ${item.folha_revisao}`}>
          <MoreHorizontal className="size-4" />
        </PopoverTrigger>
        <PopoverContent className="w-52 gap-0.5 p-1.5">
          {acao('Para o topo', <ChevronsUp className="size-4" />, () => reordenar(fila, i, 0), i === 0)}
          {acao('Subir', <ArrowUp className="size-4" />, () => reordenar(fila, i, i - 1), i === 0)}
          {acao('Descer', <ArrowDown className="size-4" />, () => reordenar(fila, i, i + 1), i === ultimo)}
          {acao('Para o fim', <ChevronsDown className="size-4" />, () => reordenar(fila, i, ultimo), i === ultimo)}
          {acao('Tirar da fila', <X className="size-4" />, () => tirar(item))}
        </PopoverContent>
      </Popover>
    </div>
  )
}

function PorNaFila({ pessoa, trilhaInicial, trilhas, candidatas, livreEm, fechar, confirmar }: { pessoa: Pessoa; trilhaInicial?: string; trilhas: Trilha[]; candidatas: Candidata[]; livreEm: (t: string) => boolean; fechar: () => void; confirmar: (cs: Candidata[]) => void }) {
  const [trilha, setTrilha] = useState(trilhaInicial && trilhas.some((t) => t.id === trilhaInicial) ? trilhaInicial : (trilhas[0]?.id ?? ''))
  const [busca, setBusca] = useState('')
  const [marcadas, setMarcadas] = useState<number[]>([])
  const daTrilha = candidatas.filter((c) => c.trilha === trilha)
  const q = busca.trim().toLowerCase()
  const lista = daTrilha.filter((c) => !q || `${c.folha} ${c.tema} ${c.etapa}`.toLowerCase().includes(q))
  const escolhidas = marcadas.map((id) => daTrilha.find((c) => c.id_lote_etapa === id)).filter(Boolean) as Candidata[]
  const marcar = (id: number) => setMarcadas((m) => (m.includes(id) ? m.filter((x) => x !== id) : [...m, id]))
  const rotuloTrilha = trilhas.find((t) => t.id === trilha)?.rotulo ?? ''
  // Livre nesta atividade (sem pendente nem fila nela): a fila anda na hora, mesmo com carga noutra (D-210).
  const livre = livreEm(trilha)
  return (
    <Dialog open onOpenChange={(o) => !o && fechar()}>
      <DialogContent className="max-w-2xl gap-4">
        <DialogHeader>
          <DialogTitle>Pôr na fila de {nomeCurto(pessoa.nome)}</DialogTitle>
          <DialogDescription>{livre ? 'Sem carga nesta atividade: o primeiro lote marcado é atribuído na hora, os outros esperam na fila.' : 'Os lotes marcados entram no fim da fila, na ordem em que você os marcar.'}</DialogDescription>
        </DialogHeader>
        {trilhas.length ? (
          <>
            <div className="flex flex-wrap items-center gap-2">
              {trilhas.length > 1 && (
                <Segmentado
                  rotulo="Atividade"
                  opcoes={trilhas.map((t) => ({ id: t.id, rotulo: t.rotulo.replace('Área Densamente Edificada', 'ADE'), contagem: candidatas.filter((c) => c.trilha === t.id).length }))}
                  ativa={trilha}
                  escolher={(t) => { setTrilha(t); setMarcadas([]) }}
                />
              )}
              <Input className="h-8 min-w-[160px] flex-1" placeholder="Buscar folha, tema ou etapa" value={busca} onChange={(e) => setBusca(e.target.value)} aria-label="Buscar lote" />
            </div>
            <div className="max-h-[50vh] overflow-auto rounded-lg border border-border">
              <table className="w-full text-nota">
                <thead className="sticky top-0 bg-preenchimento-2 text-rodape text-muted-foreground">
                  <tr>
                    <th className="w-9 px-3 py-2" />
                    <th className="px-2 py-2 text-left font-semibold">Lote</th>
                    <th className="px-2 py-2 text-left font-semibold">{ehCq(trilha) ? 'Etapa' : 'Tema · etapa'}</th>
                    <th className="px-2 py-2 text-right font-semibold">A atribuir</th>
                    <th className="px-3 py-2 text-right font-semibold">Ordem</th>
                  </tr>
                </thead>
                <tbody>
                  {lista.map((c) => {
                    const pos = marcadas.indexOf(c.id_lote_etapa)
                    return (
                      <tr key={c.id_lote_etapa} className={cn('cursor-pointer border-t border-border', pos >= 0 && 'bg-primary-suave/60')} onClick={() => marcar(c.id_lote_etapa)}>
                        <td className="px-3 py-2">
                          <input type="checkbox" checked={pos >= 0} onChange={() => marcar(c.id_lote_etapa)} onClick={(e) => e.stopPropagation()} aria-label={c.folha} />
                        </td>
                        <td className="px-2 py-2 font-semibold text-primary tab">{c.folha}</td>
                        <td className="px-2 py-2 text-texto-2">{ehCq(trilha) ? c.etapa : `${c.tema} · ${c.etapa}`}</td>
                        <td className="px-2 py-2 text-right tab">{num(c.a_atribuir)}</td>
                        <td className="px-3 py-2 text-right font-semibold text-primary">{pos >= 0 ? `${pos + 1}º` : ''}</td>
                      </tr>
                    )
                  })}
                  {!lista.length && (
                    <tr>
                      <td colSpan={5} className="px-3 py-6 text-center text-muted-foreground">
                        Nenhum lote {q ? 'com essa busca' : 'disponível nesta atividade'}.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <p className="text-nota text-muted-foreground">Nenhum lote com cargas a atribuir numa atividade que {nomeCurto(pessoa.nome)} faz.</p>
        )}
        <DialogFooter className="items-center">
          <span className="mr-auto text-nota text-texto-2">
            {escolhidas.length ? `${plural(escolhidas.length, 'lote', 'lotes')} · ${num(escolhidas.reduce((s, c) => s + c.a_atribuir, 0))} cargas, na fila de ${rotuloTrilha}` : 'Marque os lotes na ordem em que devem andar.'}
          </span>
          <Button variant="outline" onClick={fechar}>
            Cancelar
          </Button>
          <Button disabled={!escolhidas.length} onClick={() => confirmar(escolhidas)}>
            {escolhidas.length ? `Pôr ${plural(escolhidas.length, 'lote', 'lotes')} na fila` : 'Pôr na fila'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
