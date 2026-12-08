import { useEffect, useState } from 'react'
import { ArrowDown, ArrowUp, Plus, Trash2 } from 'lucide-react'
import { RotuloEstavel } from '@/components/ds'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import type { Catalogo, EtapaFluxo, FluxoCompleto, ItemReguaCQ, ListaSubEquipes, ReguaCQ } from '@/lib/api'
import { useAvisar } from '@/lib/avisos'
import { href } from '@/lib/rotas'
import { enviar, useApi } from '@/lib/useApi'
import { LQAS, NIVEIS, pct } from '../supervisao/PlanosCQ'
import { SeloResultado } from '../supervisao/ResultadoCQ'

// Editor das etapas de um fluxo da unidade: ordem, fase, nome, obrigatória, repetível, conta revisão, o padrão dos planos
// de CQ (nível de inspeção, LQA e fração crítica, só CQ, D-135) e as atividades de cada etapa (do catálogo, do projeto,
// tema e fase do fluxo). Etapa com passagens não sai.
export function EditarFluxo({ fluxo, catalogo, fechar }: { fluxo: FluxoCompleto | null; catalogo: Catalogo; fechar: () => void }) {
  const avisar = useAvisar()
  const [nome, setNome] = useState('')
  const [etapas, setEtapas] = useState<EtapaFluxo[]>([])
  const [ocupado, setOcupado] = useState(false)
  const [confirmar, setConfirmar] = useState<Confirmacao | null>(null)
  // Sub-equipe de cada etapa (D-194): quem a faz tem a preferência ao distribuir.
  const { dados: subs } = useApi<ListaSubEquipes>('/api/sub_equipes', ['equipe'])
  useEffect(() => {
    if (fluxo) {
      setNome(fluxo.nome)
      setEtapas(fluxo.etapas.map((e) => ({ ...e })))
    }
  }, [fluxo])
  if (!fluxo) return null

  const mudar = (i: number, m: Partial<EtapaFluxo>) => setEtapas((xs) => xs.map((x, k) => (k === i ? { ...x, ...m } : x)))
  const mover = (i: number, d: number) =>
    setEtapas((xs) => {
      const ys = [...xs]
      ;[ys[i], ys[i + d]] = [ys[i + d], ys[i]]
      return ys
    })
  const ativs = (fase: string) =>
    catalogo.atividades.filter((a) => a.ativo && a.cod_projeto === fluxo.cod_projeto && a.id_tema === fluxo.id_tema && a.fase === fase)
  // Etapa de CQ sem medida não se grava (D-211): o CQ não teria o que sortear e o lote pararia nela.
  const cqSemMedida = etapas.some((e) => e.fase === 'cq' && e.atividades.length === 0)

  // Régua do CQ trocada (D-193): etapas de CQ já gravadas cujo LQA ou fração crítica mudou. Ao salvar, a prévia mostra
  // as folhas em CQ abertas que mudam, e o supervisor escolhe aplicar a elas ou só aos próximos CQs.
  const original = (id?: number) => fluxo.etapas.find((x) => x.id === id)
  const reguaMudou = (e: EtapaFluxo) => {
    const o = original(e.id)
    return !!o && e.fase === 'cq' && e.lqa != null && (o.lqa !== e.lqa || (o.fracao_critica ?? null) !== (e.fracao_critica ?? null))
  }

  async function salvar() {
    const mudadas = etapas.filter(reguaMudou)
    if (mudadas.length && !confirmar) {
      setOcupado(true)
      try {
        const previas = await Promise.all(
          mudadas.map((e) => enviar<ReguaCQ>('/api/cq_regua', { id_fluxo_etapa: e.id, lqa: e.lqa, fracao_critica: e.fracao_critica, previa: true })),
        )
        const itens = previas.flatMap((r) => r.itens.filter((i) => i.muda || i.aviso))
        if (itens.length) {
          setConfirmar({ itens, etapas: mudadas.map((e) => e.id!), de: mudadas.map((e) => original(e.id)!), para: mudadas })
          return
        }
      } catch (e) {
        avisar((e as Error).message, 'erro')
        return
      } finally {
        setOcupado(false)
      }
    }
    await gravar(false)
  }

  async function gravar(aplicar: boolean) {
    setOcupado(true)
    try {
      await enviar(
        `/api/fluxos/${fluxo!.id}`,
        {
          nome,
          etapas: etapas.map((e) => {
            const cq = e.fase === 'cq'
            return { ...e, atividades: e.atividades.map((a) => a.id), fracao_critica: cq ? e.fracao_critica : null, nivel_inspecao: cq ? e.nivel_inspecao : null, lqa: cq ? e.lqa : null }
          }),
        },
        'PUT',
      )
      let aplicadas = 0
      if (aplicar && confirmar) {
        for (const id of confirmar.etapas) aplicadas += (await enviar<ReguaCQ>('/api/cq_regua', { id_fluxo_etapa: id, previa: false })).mudam
      }
      avisar(`Fluxo salvo: ${nome}${aplicadas ? `. Régua nova aplicada ${aplicadas === 1 ? 'a 1 lote em CQ' : `a ${aplicadas} lotes em CQ`}.` : ''}`)
      setConfirmar(null)
      fechar()
    } catch (e) {
      avisar((e as Error).message, 'erro')
    } finally {
      setOcupado(false)
    }
  }

  return (
    <Dialog open={!!fluxo} onOpenChange={(v) => !v && fechar()}>
      <DialogContent className="max-h-[90vh] max-w-4xl overflow-auto">
        <DialogHeader>
          <DialogTitle>Editar fluxo</DialogTitle>
          <DialogDescription>
            {fluxo.projeto} · {fluxo.tema} · {fluxo.uf}. O supervisor anda com o lote por estas etapas; o Feixe só sugere a próxima.
          </DialogDescription>
        </DialogHeader>
        <Input value={nome} onChange={(e) => setNome(e.target.value)} aria-label="Nome do fluxo" />
        <ol className="flex flex-col gap-3">
          {etapas.map((e, i) => {
            const usada = !!e.passagens
            return (
              <li key={e.id ?? `n${i}`} className="grid grid-cols-[28px_1fr_auto] gap-3 rounded-xl border border-linha p-3">
                <span className="tab pt-2 font-semibold text-muted-foreground">{i + 1}.</span>
                <div className="flex flex-col gap-2">
                  <div className="grid grid-cols-[1fr_200px] gap-2">
                    <Input value={e.nome} onChange={(x) => mudar(i, { nome: x.target.value })} aria-label="Nome da etapa" />
                    <Select
                      value={e.fase}
                      disabled={usada}
                      onChange={(x) => mudar(i, { fase: x.target.value, atividades: [], fracao_critica: null, nivel_inspecao: x.target.value === 'cq' ? 'II' : null, lqa: x.target.value === 'cq' ? 4 : null })}
                      aria-label="Fase"
                    >
                      {catalogo.fases.map((f) => (
                        <option key={f.codigo} value={f.codigo}>
                          {f.nome}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <div className="flex flex-wrap items-center gap-4">
                    {(
                      [
                        ['obrigatoria', 'Obrigatória'],
                        ['repetivel', 'Repetível'],
                        ['conta_revisao', 'Conta revisão'],
                      ] as const
                    ).map(([k, rot]) => (
                      <label key={k} className="flex items-center gap-1.5">
                        <input type="checkbox" checked={e[k]} onChange={(x) => mudar(i, { [k]: x.target.checked })} /> {rot}
                      </label>
                    ))}
                    {usada && <span className="text-rodape text-muted-foreground">{e.passagens} passagens</span>}
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <label className="flex items-center gap-1.5">
                      Sub-equipe
                      <Select className="h-7 w-56" value={e.id_sub_equipe ?? ''} onChange={(x) => mudar(i, { id_sub_equipe: x.target.value ? Number(x.target.value) : null })} aria-label="Sub-equipe da etapa">
                        <option value="">Toda a equipe</option>
                        {(subs?.itens ?? []).map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.nome} ({s.pessoas.filter((p) => !p.fora_da_equipe).length})
                          </option>
                        ))}
                      </Select>
                    </label>
                    <a className="text-rodape text-primary hover:underline" href={href('supervisao/equipe', { ver: 'sub_equipes' })}>
                      Gerenciar sub-equipes
                    </a>
                  </div>
                  {e.fase === 'cq' && (
                    <div className="flex flex-col gap-1.5 rounded-xl bg-preenchimento-2 p-2.5">
                      <div className="flex flex-wrap items-center gap-4">
                        <label className="flex items-center gap-1.5">
                          Nível de inspeção
                          <Select className="h-7 w-24" value={e.nivel_inspecao ?? ''} onChange={(x) => mudar(i, { nivel_inspecao: x.target.value || null })}>
                            <option value="">—</option>
                            {NIVEIS.map((n) => (
                              <option key={n} value={n}>
                                {n}
                              </option>
                            ))}
                          </Select>
                        </label>
                        <label className="flex items-center gap-1.5">
                          LQA
                          <Select className="h-7 w-24" value={e.lqa != null ? String(e.lqa) : ''} onChange={(x) => mudar(i, { lqa: x.target.value ? Number(x.target.value) : null })}>
                            <option value="">—</option>
                            {LQAS.map((v) => (
                              <option key={v} value={String(v)}>
                                {pct(v)}
                              </option>
                            ))}
                          </Select>
                        </label>
                        <label className="flex items-center gap-1.5">
                          Fração crítica
                          <Input
                            className="h-7 w-20"
                            type="number"
                            step="0.1"
                            placeholder="4"
                            value={e.fracao_critica ?? ''}
                            onChange={(x) => mudar(i, { fracao_critica: x.target.value ? Number(x.target.value) : null })}
                          />
                          %
                        </label>
                      </div>
                      <span className="text-rodape text-muted-foreground">
                        {e.nivel_inspecao && e.lqa != null
                          ? 'Ao abrir a etapa, o Feixe sorteia as amostras de cada atividade e gera as cargas, com este padrão; o supervisor pode trocar os parâmetros na gaveta do lote enquanto nada foi avaliado.'
                          : 'Sem nível e LQA, a etapa abre sem amostras e o supervisor cria os planos na gaveta de cada lote.'}{' '}
                        Fração crítica vazia: a de cada elemento.
                      </span>
                      {reguaMudou(e) && (
                        <span className="text-rodape font-medium text-alerta">
                          A régua mudou ({regua(original(e.id)!)} → {regua(e)}). Ao salvar, o Feixe mostra os lotes em CQ com a régua antiga e o que muda neles antes de gravar.
                        </span>
                      )}
                    </div>
                  )}
                  <div className="flex flex-wrap gap-x-4 gap-y-1">
                    {ativs(e.fase).length === 0 && e.fase !== 'cq' && <span className="text-rodape text-muted-foreground">Nenhuma atividade desta fase no catálogo para o tema.</span>}
                    {e.fase === 'cq' && e.atividades.length === 0 && (
                      <span className="text-rodape font-medium text-alerta">
                        {ativs('cq').length
                          ? 'Escolha ao menos uma medida: sem ela o CQ não tem o que sortear e o lote para nesta etapa.'
                          : 'O catálogo não tem medida de CQ para este tema: tire esta etapa do fluxo até haver uma.'}
                      </span>
                    )}
                    {ativs(e.fase).map((a) => (
                      <label key={a.id} className="flex items-center gap-1.5">
                        <input
                          type="checkbox"
                          checked={e.atividades.some((x) => x.id === a.id)}
                          onChange={(x) =>
                            mudar(i, { atividades: x.target.checked ? [...e.atividades, { id: a.id, nome: a.nome }] : e.atividades.filter((y) => y.id !== a.id) })
                          }
                        />
                        {a.medida ?? a.nome}
                      </label>
                    ))}
                  </div>
                </div>
                <div className="flex flex-col gap-1">
                  <Button size="icon-xs" variant="ghost" disabled={i === 0} onClick={() => mover(i, -1)} aria-label="Subir">
                    <ArrowUp />
                  </Button>
                  <Button size="icon-xs" variant="ghost" disabled={i === etapas.length - 1} onClick={() => mover(i, 1)} aria-label="Descer">
                    <ArrowDown />
                  </Button>
                  <Button size="icon-xs" variant="ghost" disabled={usada} onClick={() => setEtapas((xs) => xs.filter((_, k) => k !== i))} aria-label="Tirar">
                    <Trash2 />
                  </Button>
                </div>
              </li>
            )
          })}
        </ol>
        <div>
          <Button
            size="sm"
            variant="outline"
            onClick={() => setEtapas((xs) => [...xs, { fase: 'revisao', nome: 'Nova etapa', obrigatoria: false, repetivel: true, conta_revisao: false, fracao_critica: null, nivel_inspecao: null, lqa: null, atividades: [] }])}
          >
            <Plus /> Etapa
          </Button>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={fechar}>
            Cancelar
          </Button>
          <Button onClick={salvar} disabled={ocupado || !nome.trim() || cqSemMedida}>
            <RotuloEstavel ocupado={ocupado} rotulo="Salvar fluxo" rotuloOcupado="Salvando…" />
          </Button>
        </DialogFooter>
      </DialogContent>
      <AplicarRegua confirmacao={confirmar} ocupado={ocupado} gravar={gravar} voltar={() => setConfirmar(null)} />
    </Dialog>
  )
}

type Confirmacao = { itens: ItemReguaCQ[]; etapas: number[]; de: EtapaFluxo[]; para: EtapaFluxo[] }

const regua = (e: EtapaFluxo) => `LQA ${pct(e.lqa)}, fração crítica ${e.fracao_critica == null ? 'a do elemento' : pct(e.fracao_critica)}`

// Confirmação da régua nova (D-193), no formato da decisão do CQ: por lote em CQ aberto, o resultado antes e depois e o
// Ac que muda. Aplicar recalcula só o Ac; as amostras e as avaliações ficam. Sem aplicar, a régua vale para os próximos.
function AplicarRegua({ confirmacao, ocupado, gravar, voltar }: { confirmacao: Confirmacao | null; ocupado: boolean; gravar: (aplicar: boolean) => void; voltar: () => void }) {
  const [aplicar, setAplicar] = useState(true)
  useEffect(() => setAplicar(true), [confirmacao])
  const itens = confirmacao?.itens ?? []
  const n = itens.filter((i) => i.muda).length
  const mudamResultado = itens.filter((i) => i.muda && i.resultado_antes !== i.resultado_depois).length
  const lotes = (k: number) => (k === 1 ? '1 lote' : `${k} lotes`)
  return (
    <Dialog open={!!confirmacao} onOpenChange={(v) => !v && voltar()}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Régua nova do CQ</DialogTitle>
          <DialogDescription>
            {confirmacao && confirmacao.para.map((e, k) => `${e.nome}: ${regua(confirmacao.de[k])} → ${regua(e)}.`).join(' ')} {lotes(n)} em CQ {n === 1 ? 'tem' : 'têm'} planos com a régua antiga
            {mudamResultado ? `, e ${lotes(mudamResultado)} ${mudamResultado === 1 ? 'muda' : 'mudam'} de resultado` : ''}. As amostras e as avaliações ficam como estão; só o Ac de cada plano é recalculado pela letra-código. Lotes com o CQ já decidido não mudam.
          </DialogDescription>
        </DialogHeader>
        <div className="flex max-h-[50vh] flex-col gap-2.5 overflow-auto">
          {itens.map((i) => (
            <div key={i.id_lote_etapa} className="flex flex-col gap-1 rounded-xl bg-preenchimento-2 px-4 py-3">
              <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                <b className="tab">{i.folha_revisao}</b>
                {i.resultado_antes && <SeloResultado resultado={i.resultado_antes} />}
                {i.resultado_depois && i.resultado_depois !== i.resultado_antes && (
                  <>
                    <span aria-hidden className="text-terciario">
                      →
                    </span>
                    <span className={aplicar ? undefined : 'opacity-50'}>
                      <SeloResultado resultado={i.resultado_depois} />
                    </span>
                  </>
                )}
              </div>
              {i.frase && <span className="text-nota text-texto-2">{i.frase}</span>}
              {i.aviso && <span className="text-rodape text-alerta">{i.aviso}</span>}
            </div>
          ))}
        </div>
        <label className="flex items-start gap-2">
          <input type="checkbox" className="mt-1" checked={aplicar} onChange={(e) => setAplicar(e.target.checked)} />
          <span>
            Aplicar também {n === 1 ? 'ao lote' : `aos ${n} lotes`} em CQ
            <span className="block text-rodape text-muted-foreground">Cada um ganha no histórico a régua antes e depois e o resultado. Sem isso, a régua nova vale só para os próximos CQs, e a gaveta de cada lote oferece aplicar depois.</span>
          </span>
        </label>
        <DialogFooter>
          <Button variant="outline" onClick={voltar}>
            Voltar
          </Button>
          <Button disabled={ocupado} onClick={() => gravar(aplicar)}>
            <RotuloEstavel ocupado={ocupado} rotulo={aplicar ? `Salvar e aplicar a ${lotes(n)}` : 'Salvar só para os próximos CQs'} rotuloOcupado="Salvando…" />
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
