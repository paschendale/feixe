import { useEffect, useMemo, useState } from 'react'
import { Colunas, Espera, Nota, RotuloEstavel, Tabela } from '@/components/ds'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Select } from '@/components/ui/select'
import type { PessoaDistribuir, SugestaoDistribuicao } from '@/lib/api'
import { useAvisar } from '@/lib/avisos'
import { contarLotes, nomeCompleto, nomeCurto, num, oLote, plural } from '@/lib/formato'
import { enviar } from '@/lib/useApi'
import { cn } from '@/lib/utils'
import { DistribuirCQ } from './DistribuirCQ'
import { EscolhaSubEquipe, subEquipeDoCorpo } from './EscolhaSubEquipe'

type Destino = { tipo: 'agora' } | { tipo: 'fila'; posicao: number } | { tipo: 'ja' } | { tipo: 'fica' } | null
type Folha = SugestaoDistribuicao['folhas'][number]

function situacao(p: PessoaDistribuir) {
  const agora = p.pendentes ? `${num(p.pendentes)} pendentes` : 'sem carga'
  return p.na_fila ? `${agora} · ${p.na_fila} na fila` : agora
}

// Distribuir (D-109): uma folha por pessoa, sempre. Quem está sem carga recebe a folha agora, e a etapa começa; quem
// já tem, recebe na fila e pega quando terminar o que tem. O Feixe sugere (perfil da fase, quem tem menos nas mãos,
// nunca quem fez a etapa anterior da folha); o supervisor confere e troca o que quiser.
// Redistribuir (D-112): folha que já está com alguém aparece com "Deixar com Fulano"; escolher outra pessoa tira dela as
// cargas pendentes (as concluídas ficam com quem fez) e a folha segue a mesma regra: agora, se a pessoa está sem carga;
// senão, na fila.

const comQuem = (f: Folha) => f.com.map((p) => nomeCurto(p.nome)).join(', ')
const comQuemCompleto = (f: Folha) => f.com.map((p) => nomeCompleto(p.nome, p.conta)).join(', ')
// A escolha não muda nada: vazio, ou a única pessoa que já está com a folha.
const semMudanca = (f: Folha, c: string | undefined) => !c || (f.com.length === 1 && f.com[0].conta === c) || c === f.na_fila_de
// `etapas`: logo depois de abrir etapas (Esperando você), só essas passagens; sem elas, toda passagem aberta dos lotes.
// `subInicial`: a escolha de "Sugerir entre" ao abrir (o editor de sub-equipe abre já nela, para redistribuir).
export function Distribuir({ lotes, etapas, fechar, subInicial }: { lotes: number[]; etapas?: number[]; fechar: (feito: boolean) => void; subInicial?: string }) {
  const avisar = useAvisar()
  const [dados, setDados] = useState<SugestaoDistribuicao | null>(null)
  const [escolha, setEscolha] = useState<Record<number, string>>({})
  const [ocupado, setOcupado] = useState(false)
  const [cqAgora, setCqAgora] = useState(false)
  // A sugestão que falhou não fica "Montando…" para sempre: mostra o erro e deixa tentar de novo.
  const [erro, setErro] = useState<string | null>(null)
  const [tentativa, setTentativa] = useState(0)
  // Sub-equipe da sugestão (D-198): '' = a de cada etapa, '0' = toda a equipe, ou um id.
  const [sub, setSub] = useState(subInicial ?? '')

  useEffect(() => {
    setDados(null)
    setErro(null)
    setCqAgora(false)
    if (!lotes.length) return
    let vivo = true
    enviar<SugestaoDistribuicao>('/api/distribuir/sugestao', { lotes, lote_etapas: etapas, sub_equipe: subEquipeDoCorpo(sub) })
      .then((d) => {
        if (!vivo) return
        setDados(d)
        setEscolha(Object.fromEntries(d.folhas.map((f) => [f.id_lote_etapa, f.sugerida ?? ''])))
      })
      .catch((e) => vivo && setErro((e as Error).message))
    return () => {
      vivo = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lotes.join(','), etapas?.join(','), tentativa, sub])

  const pessoa = useMemo(() => new Map((dados?.pessoas ?? []).map((p) => [p.conta, p])), [dados])
  // CQ (D-147): as amostras se repartem por proporção entre avaliadores, num diálogo próprio (`DistribuirCQ`). Aqui
  // ficam só as folhas da produção; com as duas na seleção, o CQ abre à parte pelo aviso.
  const ehCq = (f: Folha) => f.fase === 'cq'
  // Memorizada: uma lista nova a cada render fazia o diálogo do CQ pedir a sugestão de novo, sem parar.
  const lotesCq = useMemo(() => [...new Set((dados?.folhas ?? []).filter((f) => f.fase === 'cq').map((f) => f.id_lote))], [dados])
  const daProducao = (dados?.folhas ?? []).filter((f) => !ehCq(f))
  const distribuiveis = daProducao.filter((f) => f.a_atribuir > 0 || f.com.length > 0)
  const nada = daProducao.filter((f) => !f.a_atribuir && !f.com.length)
  const comAlguem = distribuiveis.filter((f) => f.com.length > 0).length

  // O que vai acontecer, na ordem da lista: a primeira folha de quem está livre é dele agora, as outras vão para a fila.
  // Quem perde uma folha na redistribuição fica com menos pendentes (e pode ficar livre para receber outra).
  const destinos = useMemo(() => {
    const pendentes = new Map((dados?.pessoas ?? []).map((p) => [p.conta, p.pendentes]))
    for (const f of distribuiveis) {
      const c = escolha[f.id_lote_etapa]
      if (semMudanca(f, c)) continue
      for (const p of f.com) if (p.conta !== c) pendentes.set(p.conta, (pendentes.get(p.conta) ?? 0) - p.pendentes)
    }
    const livre = new Map((dados?.pessoas ?? []).map((p) => [p.conta, !pendentes.get(p.conta) && !p.na_fila]))
    const fila = new Map((dados?.pessoas ?? []).map((p) => [p.conta, p.na_fila]))
    const d: Record<number, Destino> = {}
    for (const f of distribuiveis) {
      const c = escolha[f.id_lote_etapa]
      if (!c) d[f.id_lote_etapa] = f.com.length ? { tipo: 'fica' } : null
      else if (c === f.na_fila_de) d[f.id_lote_etapa] = { tipo: 'ja' }
      else if (f.com.some((p) => p.conta === c)) d[f.id_lote_etapa] = f.com.length === 1 ? { tipo: 'fica' } : { tipo: 'agora' }
      else if (livre.get(c)) {
        d[f.id_lote_etapa] = { tipo: 'agora' }
        livre.set(c, false)
      } else {
        fila.set(c, (fila.get(c) ?? 0) + 1)
        d[f.id_lote_etapa] = { tipo: 'fila', posicao: fila.get(c)! }
      }
    }
    return d
  }, [dados, escolha, distribuiveis])

  const itens = distribuiveis.filter((f) => !semMudanca(f, escolha[f.id_lote_etapa]))
  const nTroca = itens.filter((f) => f.com.length > 0).length
  const nAgora = Object.values(destinos).filter((d) => d?.tipo === 'agora').length
  const nFila = Object.values(destinos).filter((d) => d?.tipo === 'fila').length
  const sem = distribuiveis.filter((f) => !escolha[f.id_lote_etapa] && !f.com.length).length

  async function distribuir() {
    setOcupado(true)
    try {
      const r = await enviar<{ agora: unknown[]; na_fila: unknown[]; erros: { id_lote_etapa: number; erro: string }[] }>('/api/distribuir', {
        itens: itens.map((f) => ({ id_lote_etapa: f.id_lote_etapa, responsavel: escolha[f.id_lote_etapa] })),
      })
      const partes = [r.agora.length && `${plural(r.agora.length, 'lote entregue', 'lotes entregues')} agora (a etapa começou)`, r.na_fila.length && `${plural(r.na_fila.length, 'lote', 'lotes')} na fila`]
      avisar(`Distribuído: ${partes.filter(Boolean).join(', ')}.`)
      r.erros.forEach((e) => avisar(e.erro, 'erro'))
      fechar(true)
    } catch (e) {
      avisar((e as Error).message, 'erro')
    } finally {
      setOcupado(false)
    }
  }

  // Fechado (sem folhas), o diálogo do CQ fecha junto: ele abre a partir de `dados`, que é de antes de fechar.
  if (lotes.length && dados && lotesCq.length && (cqAgora || !daProducao.length)) return <DistribuirCQ lotes={lotesCq} fechar={fechar} subInicial={sub} />

  return (
    <Dialog open={lotes.length > 0} onOpenChange={(v) => !v && !ocupado && fechar(false)}>
      <DialogContent className="max-w-3xl" travado={ocupado}>
        <DialogHeader>
          <DialogTitle>
            Distribuir {distribuiveis.length > 1 ? contarLotes(distribuiveis) : oLote(distribuiveis[0]?.tipo)}
          </DialogTitle>
          <DialogDescription>
            Um lote por pessoa. Quem está sem carga recebe agora e a etapa começa; quem já tem, recebe na fila e pega o lote quando terminar o que tem. A sugestão evita quem fez a etapa anterior do lote e, em etapa com sub-equipe, sai dela primeiro.
            {comAlguem > 0 && ' Lote que já está com alguém fica com a pessoa; escolha outra para redistribuir: as cargas pendentes saem de quem estava (as concluídas continuam dela). Com uma sub-equipe escolhida em Sugerir entre, o lote que está com quem não é dela já vem sugerido para alguém dela.'}
          </DialogDescription>
        </DialogHeader>
        <EscolhaSubEquipe valor={sub} mudar={setSub} disabled={ocupado} />
        {/* Enquanto a sugestão chega, o espaço da tabela já fica reservado (uma linha por folha): o diálogo não salta. */}
        {!dados && erro && (
          <Nota tom="perigo" titulo="Não deu para montar a sugestão" acao={<Button size="sm" variant="outline" onClick={() => setTentativa((n) => n + 1)}>Tentar de novo</Button>}>
            {erro}
          </Nota>
        )}
        {!dados && !erro && (
          <div className="flex flex-col justify-center" style={{ height: `min(${37 + 57 * lotes.length}px, 52vh)` }}>
            <Espera titulo="Montando a sugestão…">Quem está com carga, quem está livre e quem fez a etapa anterior de cada lote.</Espera>
          </div>
        )}
        {dados && distribuiveis.length === 0 && (
          <p className="text-muted-foreground">
            Nenhum destes lotes tem cargas a distribuir: abra a próxima etapa deles, que já sai com as cargas.
          </p>
        )}
        {dados && distribuiveis.length > 0 && (
          <Tabela fixa compacta className="max-h-[52vh] overflow-auto">
              <Colunas larguras={['28%', '44%', undefined]} />
              <thead className="sticky top-0 bg-card">
                <tr>
                  <th>Lote</th>
                  <th>Para</th>
                  <th>Recebe</th>
                </tr>
              </thead>
              <tbody>
                {distribuiveis.map((f) => {
                  const c = escolha[f.id_lote_etapa]
                  const d = destinos[f.id_lote_etapa]
                  return (
                    <tr key={f.id_lote_etapa}>
                      <td>
                        <b className="tab">{f.folha_revisao}</b>
                        <span className="block text-rodape text-muted-foreground">
                          {f.etapa} · {f.fase === 'correcao_inspecao' && f.cargas === 1 ? `${f.tipo === 'folha' ? 'a folha inteira' : 'o lote inteiro'}: tratar as ocorrências` : plural(f.a_atribuir + f.com.reduce((n, p) => n + p.pendentes, 0), 'carga', 'cargas')}
                        </span>
                      </td>
                      <td>
                        <Select className="h-8 w-full text-nota" title={c ? nomeCompleto(pessoa.get(c)?.nome, c) : f.com.length ? comQuemCompleto(f) : undefined} value={c ?? ''} onChange={(e) => setEscolha((x) => ({ ...x, [f.id_lote_etapa]: e.target.value }))} aria-label={`Quem recebe ${f.tipo === 'folha' ? 'a' : 'o'} ${f.folha_revisao}`}>
                          <option value="">{f.com.length ? `Deixar com ${comQuem(f)}` : 'Não distribuir agora'}</option>
                          {(() => {
                            const opcao = (p: PessoaDistribuir) => (
                              <option key={p.conta} value={p.conta} title={nomeCompleto(p.nome, p.conta)}>
                                {nomeCurto(p.nome)} · {situacao(p)}
                                {f.com.some((x) => x.conta === p.conta) ? ` · está com ${oLote(f.tipo)}` : f.anteriores.includes(p.conta) ? ' · fez a etapa anterior' : ''}
                              </option>
                            )
                            // Sub-equipe da etapa primeiro (D-194); as outras pessoas da unidade continuam na lista.
                            const sub = f.sub_equipe
                            if (!sub) return dados.pessoas.map(opcao)
                            const dela = dados.pessoas.filter((p) => sub.contas.includes(p.conta))
                            const outras = dados.pessoas.filter((p) => !sub.contas.includes(p.conta))
                            return (
                              <>
                                {dela.length > 0 && <optgroup label={`Sub-equipe ${sub.nome}`}>{dela.map(opcao)}</optgroup>}
                                {outras.length > 0 && <optgroup label="Outras pessoas da unidade">{outras.map(opcao)}</optgroup>}
                              </>
                            )
                          })()}
                        </Select>
                        {c && f.sub_equipe && !f.sub_equipe.contas.includes(c) && (
                          <span className="mt-0.5 block text-rodape text-alerta">Fora da sub-equipe {f.sub_equipe.nome}{sub === "" ? ", que faz esta etapa" : ""}.</span>
                        )}
                        {c && f.anteriores.includes(c) && <span className="mt-0.5 block text-rodape text-alerta">Esta pessoa trabalhou na etapa anterior {f.tipo === 'folha' ? 'desta folha' : 'deste lote'}: a revisão deixa de ser às cegas.</span>}
                      </td>
                      <td className={cn('text-nota', d?.tipo === 'agora' && 'font-semibold text-primary')}>
                        {d?.tipo === 'agora' && 'agora'}
                        {d?.tipo === 'fila' && `na fila (${d.posicao}ª)`}
                        {d?.tipo === 'ja' && `já está na fila de ${nomeCurto(pessoa.get(c)?.nome)}`}
                        {d?.tipo === 'fica' && <span className="text-muted-foreground" title={comQuemCompleto(f)}>continua com {comQuem(f)}</span>}
                        {!d && <span className="text-muted-foreground">fica a atribuir</span>}
                        {d && d.tipo !== 'fica' && f.com.some((p) => p.conta !== c) && (
                          <span className="block text-rodape text-muted-foreground" title={f.com.filter((p) => p.conta !== c).map((p) => nomeCompleto(p.nome, p.conta)).join(', ')}>
                            sai de {f.com.filter((p) => p.conta !== c).map((p) => `${nomeCurto(p.nome)} (${plural(p.pendentes, 'pendente', 'pendentes')})`).join(', ')}
                          </span>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
          </Tabela>
        )}
        {nada.length > 0 && (
          <p className="text-rodape text-muted-foreground">
            Sem cargas a distribuir: {nada.map((f) => f.folha_revisao).join(', ')} ({nada.some((f) => f.cargas) ? 'todas concluídas' : 'a etapa não tem cargas'}).
          </p>
        )}
        {lotesCq.length > 0 && (
          <Nota
            tom="info"
            acao={
              <Button size="sm" variant="tinted" onClick={() => setCqAgora(true)}>
                Distribuir as amostras
              </Button>
            }
          >
            {contarLotes(lotesCq.map((id) => ({ tipo: dados?.folhas.find((f) => f.id_lote === id)?.tipo })))} {lotesCq.length === 1 ? 'está' : 'estão'} no CQ: as amostras se repartem entre avaliadores, à parte.
          </Nota>
        )}
        {ocupado && <Espera titulo={`Distribuindo ${plural(itens.length, 'lote', 'lotes')}…`}>Gravando quem recebe cada um e andando as filas. A janela fecha sozinha quando terminar.</Espera>}
        <DialogFooter className="items-center gap-3 sm:justify-between">
          <span className="text-nota text-muted-foreground">
            {[nTroca && `${contarLotes(itens.filter((f) => f.com.length > 0))} ${nTroca === 1 ? 'muda' : 'mudam'} de mão`, nAgora && `${plural(nAgora, 'pessoa recebe', 'pessoas recebem')} agora`, nFila && `${contarLotes(distribuiveis.filter((f) => destinos[f.id_lote_etapa]?.tipo === 'fila'))} ${nFila === 1 ? 'vai' : 'vão'} para a fila`, sem && `${plural(sem, 'fica', 'ficam')} a atribuir`].filter(Boolean).join(' · ')}
          </span>
          <div className="flex gap-2">
            <Button variant="outline" disabled={ocupado} onClick={() => fechar(false)}>
              Depois
            </Button>
            <Button onClick={distribuir} disabled={!itens.length || ocupado}>
              <RotuloEstavel ocupado={ocupado} rotulo="Distribuir" rotuloOcupado="Distribuindo…" />
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
