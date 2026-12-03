import { LoaderCircle } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Colunas, Espera, Nota, RotuloEstavel, Tabela } from '@/components/ds'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import type { ResultadoDistribuicaoCQ, SugestaoDistribuicaoCQ } from '@/lib/api'
import { useAvisar } from '@/lib/avisos'
import { contarLotes, lista, nomeCompleto, nomeCurto, num, oLote, plural, soFolhas } from '@/lib/formato'
import { enviar } from '@/lib/useApi'
import { cn } from '@/lib/utils'
import { EscolhaSubEquipe, subEquipeDoCorpo } from './EscolhaSubEquipe'

type Pessoa = SugestaoDistribuicaoCQ['pessoas'][number]
const folhasTxt = (fs: string[]) => (fs.length <= 6 ? lista(fs) : `${lista(fs.slice(0, 5))} e mais ${num(fs.length - 5)}`)
const iguais = (contas: string[], total: number) => Object.fromEntries(contas.map((c) => [c, total / Math.max(1, contas.length)]))

// Distribuir as amostras de CQ (D-147). No CQ várias pessoas avaliam a mesma folha: as amostras das folhas escolhidas
// se juntam e se repartem entre os avaliadores escolhidos, na proporção do peso de cada um (em % ou em amostras, a
// mesma coisa vista de dois jeitos), com uma fatia de cada elemento para cada um. Sem fila: recebem agora e a etapa de
// CQ começa. O diálogo começa pela pergunta: a equipe do último CQ desta etapa (ou a que já está com as folhas), para
// reutilizar ou trocar; sem nenhuma, vai direto à escolha. Quem executou a folha não avalia (regra fixa).
export function DistribuirCQ({ lotes, fechar, subInicial = '' }: { lotes: number[]; fechar: (feito: boolean) => void; subInicial?: string }) {
  const avisar = useAvisar()
  const [dados, setDados] = useState<SugestaoDistribuicaoCQ | null>(null)
  const [pergunta, setPergunta] = useState(false)
  const [pesos, setPesos] = useState<Record<string, number>>({})
  const [previa, setPrevia] = useState<ResultadoDistribuicaoCQ | null>(null)
  const [erroPrevia, setErroPrevia] = useState<string | null>(null)
  const [ocupado, setOcupado] = useState(false)
  // Sugestão que falhou: o erro e tentar de novo, em vez de "Montando…" para sempre. `calculando`: a prévia da
  // divisão está sendo refeita (o rodapé não mostra a conta velha, e Distribuir espera a nova).
  const [erro, setErro] = useState<string | null>(null)
  const [tentativa, setTentativa] = useState(0)
  const [calculando, setCalculando] = useState(false)
  const pedido = useRef(0)
  const chave = lotes.join(',')
  // Sub-equipe da sugestão (D-198): '' = a de cada etapa, '0' = toda a equipe, ou um id (marcada em partes iguais).
  const [sub, setSub] = useState(subInicial)

  useEffect(() => {
    if (!chave) return
    let vivo = true
    setDados(null)
    setErro(null)
    setPrevia(null)
    enviar<SugestaoDistribuicaoCQ>('/api/distribuir_cq/sugestao', { lotes: chave.split(',').map(Number), sub_equipe: subEquipeDoCorpo(sub) })
      .then((d) => {
        if (!vivo) return
        setDados(d)
        const sugeridos = d.pessoas.filter((p) => p.peso > 0)
        // Sub-equipe escolhida no seletor: já vem marcada, sem a pergunta.
        const escolhida = Number(sub) > 0 && d.origem === 'sub_equipe'
        setPergunta(sugeridos.length > 0 && !escolhida)
        setPesos(d.origem === 'atual' || escolhida ? Object.fromEntries(sugeridos.map((p) => [p.conta, p.peso])) : {})
      })
      .catch((e) => vivo && setErro((e as Error).message))
    return () => {
      vivo = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chave, tentativa, sub])

  const escolhidos = useMemo(() => Object.keys(pesos), [pesos])
  const validos = useMemo(() => Object.fromEntries(Object.entries(pesos).filter(([, p]) => p > 0)), [pesos])
  const total = dados?.total ?? 0
  const soma = Object.values(validos).reduce((a, b) => a + b, 0)

  // A prévia vem do servidor (a mesma conta que grava), um instante depois da última mudança.
  useEffect(() => {
    if (!dados || !total || pergunta) return
    if (!Object.keys(validos).length) {
      setPrevia(null)
      setErroPrevia(null)
      setCalculando(false)
      return
    }
    const n = ++pedido.current
    setCalculando(true)
    const t = window.setTimeout(() => {
      enviar<ResultadoDistribuicaoCQ>('/api/distribuir_cq', { lotes: chave.split(',').map(Number), pesos: validos, previa: true })
        .then((r) => {
          if (n !== pedido.current) return
          setPrevia(r)
          setErroPrevia(null)
        })
        .catch((e) => n === pedido.current && setErroPrevia((e as Error).message))
        .finally(() => n === pedido.current && setCalculando(false))
    }, 250)
    return () => window.clearTimeout(t)
  }, [dados, total, pergunta, validos, chave])

  const porConta = useMemo(() => new Map((dados?.pessoas ?? []).map((p) => [p.conta, p])), [dados])
  const doServidor = useMemo(() => new Map((previa?.pessoas ?? []).map((p) => [p.conta, p])), [previa])
  const sugeridos = (dados?.pessoas ?? []).filter((p) => p.peso > 0)
  const paraAdicionar = (dados?.pessoas ?? []).filter((p) => !(p.conta in pesos))
  const elementos = dados?.elementos ?? []
  const pct = (p: number) => (total ? Math.round((1000 * p) / total) / 10 : 0)

  function reutilizar() {
    setPesos(Object.fromEntries(sugeridos.map((p) => [p.conta, p.peso])))
    setPergunta(false)
  }
  function outras() {
    setPesos({})
    setPergunta(false)
  }
  function adicionar(conta: string) {
    if (!conta) return
    // Quem entra divide em partes iguais com os que já estão; o supervisor ajusta depois.
    setPesos((x) => iguais([...Object.keys(x), conta], total))
  }
  function tirar(conta: string) {
    setPesos((x) => {
      const { [conta]: _, ...resto } = x
      return resto
    })
  }

  async function distribuir() {
    setOcupado(true)
    try {
      const r = await enviar<ResultadoDistribuicaoCQ>('/api/distribuir_cq', { lotes, pesos: validos, previa: false })
      const quem = r.pessoas.filter((p) => p.total > p.avaliadas).map((p) => `${nomeCurto(p.nome)} (${num(p.total - p.avaliadas)})`)
      avisar(`Amostras distribuídas: ${plural(r.movidas, 'mudou de mão', 'mudaram de mão')}. A avaliar com cada um: ${lista(quem)}. A etapa de CQ começou.`)
      fechar(true)
    } catch (e) {
      avisar((e as Error).message, 'erro')
    } finally {
      setOcupado(false)
    }
  }

  const nFolhas = dados?.folhas.length ?? lotes.length
  const avaliadas = (dados?.folhas ?? []).reduce((n, f) => n + f.avaliadas, 0)
  const nomes = (ps: Pessoa[]) => lista(ps.map((p) => `${nomeCurto(p.nome)} (${pct(p.peso)}%)`))
  return (
    <Dialog open={lotes.length > 0} onOpenChange={(v) => !v && !ocupado && fechar(false)}>
      <DialogContent className="max-w-3xl" travado={ocupado}>
        <DialogHeader>
          <DialogTitle>Distribuir as amostras de {nFolhas === 1 && dados?.folhas[0] ? dados.folhas[0].folha_revisao : dados ? contarLotes(dados.folhas) : plural(nFolhas, 'lote', 'lotes')}</DialogTitle>
          <DialogDescription>
            As amostras {nFolhas > 1 ? `${soFolhas(dados?.folhas ?? []) ? 'das folhas' : 'dos lotes'} se juntam e ` : ''}se repartem entre os avaliadores que você escolher, na proporção de cada um, com uma fatia de cada elemento para cada pessoa. Quem recebe começa agora, sem fila. Quem executou {nFolhas === 1 ? oLote(dados?.folhas[0]?.tipo) : soFolhas(dados?.folhas ?? []) ? 'a folha' : 'o lote'} não avalia.
          </DialogDescription>
        </DialogHeader>
        <EscolhaSubEquipe valor={sub} mudar={setSub} disabled={ocupado} />
        {!dados && erro && (
          <Nota tom="perigo" titulo="Não deu para montar a sugestão" acao={<Button size="sm" variant="outline" onClick={() => setTentativa((n) => n + 1)}>Tentar de novo</Button>}>
            {erro}
          </Nota>
        )}
        {!dados && !erro && (
          <div className="flex h-[200px] flex-col justify-center">
            <Espera titulo="Montando a sugestão…">As amostras de cada lote e quem pode avaliar, conforme o perfil no projeto.</Espera>
          </div>
        )}
        {dados && !total && <p className="text-muted-foreground">Nenhum destes lotes tem amostras de CQ: os planos ainda não foram criados (gaveta do lote).</p>}
        {dados && total > 0 && (
          <p className="text-nota text-texto-2">
            <b className="text-foreground">{plural(total, 'amostra', 'amostras')}</b> em {folhasTxt(dados.folhas.map((f) => f.folha_revisao))}
            {avaliadas > 0 && `, ${num(avaliadas)} já avaliadas (ficam com quem avaliou)`} · {elementos.map((e) => `${e.elemento} ${num(e.amostras)}`).join(' · ')}
          </p>
        )}

        {dados && total > 0 && pergunta && (
          <div className="flex flex-col gap-3 rounded-xl bg-info-suave px-4 py-3.5">
            <span>
              {dados.origem === 'atual' ? (
                <>
                  {soFolhas(dados.folhas) ? 'Estas folhas já estão' : 'Estes lotes já estão'} com <b title={sugeridos.map((p) => nomeCompleto(p.nome, p.conta)).join(', ')}>{nomes(sugeridos)}</b>. Manter esta equipe e ajustar a divisão?
                </>
              ) : dados.origem === 'sub_equipe' ? (
                <>
                  A sub-equipe {dados.sub_equipe} faz esta etapa: <b title={sugeridos.map((p) => nomeCompleto(p.nome, p.conta)).join(', ')}>{nomes(sugeridos)}</b>. Dividir as amostras entre eles, em partes iguais?
                </>
              ) : (
                <>
                  No último CQ desta etapa ({dados.origem_folha}) avaliaram <b title={sugeridos.map((p) => nomeCompleto(p.nome, p.conta)).join(', ')}>{nomes(sugeridos)}</b>. Reutilizar esta equipe, na mesma proporção?
                </>
              )}
            </span>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" onClick={reutilizar}>
                {dados.origem === 'atual' ? 'Manter e ajustar' : dados.origem === 'sub_equipe' ? 'Dividir entre eles' : 'Reutilizar'}
              </Button>
              <Button size="sm" variant="outline" onClick={outras}>
                Escolher outras pessoas
              </Button>
            </div>
          </div>
        )}

        {dados && total > 0 && !pergunta && (
          <>
            {escolhidos.length > 0 ? (
              <Tabela fixa compacta className="max-h-[42vh] overflow-auto">
                  <Colunas larguras={['30%', '12%', '14%', undefined, '40px']} />
                  <thead className="sticky top-0 bg-card">
                    <tr>
                      <th>Avaliador</th>
                      <th>%</th>
                      <th>Amostras</th>
                      <th>Fica com</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {escolhidos.map((conta) => {
                      const p = porConta.get(conta)
                      const peso = pesos[conta] ?? 0
                      const r = doServidor.get(conta)
                      return (
                        <tr key={conta}>
                          <td>
                            <b className="block truncate" title={nomeCompleto(p?.nome ?? conta, conta)}>{nomeCurto(p?.nome ?? conta)}</b>
                            <span className="block truncate text-rodape text-muted-foreground">
                              {p?.pendentes ? `${num(p.pendentes)} pendentes agora` : 'sem carga agora'}
                              {p?.com ? ` · está com ${num(p.com)} destas` : ''}
                            </span>
                            {!!p?.nao_avalia.length && (
                              <span className="block truncate text-rodape text-alerta" title={`Executou ${p.nao_avalia.join(', ')}: fica fora destes lotes, as amostras deles vão para os outros.`}>
                                fora de {folhasTxt(p.nao_avalia)} (executou)
                              </span>
                            )}
                          </td>
                          <td>
                            <Input type="number" min={0} max={100} step={1} className="h-8 text-nota" value={pct(peso)} onChange={(e) => setPesos((x) => ({ ...x, [conta]: Math.max(0, (Number(e.target.value) * total) / 100) }))} aria-label={`Porcentagem de ${p?.nome ?? conta}`} />
                          </td>
                          <td>
                            <Input type="number" min={0} max={total} step={1} className="h-8 text-nota" value={Math.round(peso)} onChange={(e) => setPesos((x) => ({ ...x, [conta]: Math.max(0, Number(e.target.value)) }))} aria-label={`Amostras de ${p?.nome ?? conta}`} />
                          </td>
                          <td className="text-nota">
                            {r ? (
                              <>
                                <b className="tab">{plural(r.total, 'amostra', 'amostras')}</b>
                                {(r.recebe > 0 || r.perde > 0) && <span className="text-rodape text-muted-foreground"> ({[r.recebe && `+${num(r.recebe)}`, r.perde && `−${num(r.perde)}`].filter(Boolean).join(' ')})</span>}
                                <span className="block truncate text-rodape text-muted-foreground" title={elementos.map((e) => `${e.elemento}: ${num(r.por_elemento[e.id_atividade] ?? 0)}`).join('\n')}>
                                  {elementos.map((e) => `${e.elemento} ${num(r.por_elemento[e.id_atividade] ?? 0)}`).join(' · ')}
                                </span>
                              </>
                            ) : (
                              <span className="text-muted-foreground">{peso > 0 ? '…' : 'nada'}</span>
                            )}
                          </td>
                          <td className="pr-2 pl-0 text-right">
                            <Button size="sm" variant="ghost" className="h-7 px-2 text-muted-foreground" onClick={() => tirar(conta)} aria-label={`Tirar ${p?.nome ?? conta}`} title="Tirar da divisão">
                              ×
                            </Button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
              </Tabela>
            ) : (
              <p className="rounded-xl border border-dashed border-input px-3.5 py-3 text-nota text-muted-foreground">Escolha quem vai avaliar: cada pessoa que você adicionar divide as amostras em partes iguais com as outras, e depois você ajusta a proporção.</p>
            )}
            <div className="flex flex-wrap items-center gap-2">
              <Select className="h-8 w-[320px] max-w-full text-nota" value="" onChange={(e) => adicionar(e.target.value)} aria-label="Adicionar avaliador">
                <option value="">Adicionar avaliador…</option>
                {(() => {
                  const opcao = (p: (typeof paraAdicionar)[number]) => (
                    <option key={p.conta} value={p.conta} disabled={!!p.motivo} title={nomeCompleto(p.nome, p.conta)}>
                      {nomeCurto(p.nome)} · {p.motivo ?? (p.pendentes ? `${num(p.pendentes)} pendentes` : 'sem carga')}
                      {!p.motivo && p.nao_avalia.length ? ` · fora de ${plural(p.nao_avalia.length, 'lote', 'lotes')} (executou)` : ''}
                    </option>
                  )
                  // Sub-equipe da etapa primeiro (D-194); as outras pessoas da unidade continuam na lista.
                  if (!dados.sub_equipe) return paraAdicionar.map(opcao)
                  const dela = paraAdicionar.filter((p) => p.na_sub_equipe)
                  const outras = paraAdicionar.filter((p) => !p.na_sub_equipe)
                  return (
                    <>
                      {dela.length > 0 && <optgroup label={`Sub-equipe ${dados.sub_equipe}`}>{dela.map(opcao)}</optgroup>}
                      {outras.length > 0 && <optgroup label="Outras pessoas da unidade">{outras.map(opcao)}</optgroup>}
                    </>
                  )
                })()}
              </Select>
              {escolhidos.length > 1 && (
                <Button size="sm" variant="outline" onClick={() => setPesos(iguais(escolhidos, total))}>
                  Partes iguais
                </Button>
              )}
              {dados.sem_perfil_v && <span className="text-rodape text-muted-foreground">Ninguém tem perfil de avaliador (V) no projeto: a lista traz a equipe toda.</span>}
            </div>
            {dados.fora.length > 0 && <p className="text-rodape text-muted-foreground">Ficam de fora: {dados.fora.map((f) => `${f.folha_revisao ?? `folha ${f.id_lote}`} (${f.motivo})`).join('; ')}.</p>}
          </>
        )}

        {!pergunta && previa && previa.sem_avaliador.length > 0 && (
          <Nota tom="alerta">
            Ficam sem avaliador: {previa.sem_avaliador.map((x) => `${x.folha_revisao} (${plural(x.amostras, 'amostra', 'amostras')})`).join(', ')}. Todos os escolhidos executaram {previa.sem_avaliador.length === 1 ? 'este lote' : 'estes lotes'}: adicione alguém que possa avaliar.
          </Nota>
        )}
        {ocupado && <Espera titulo="Distribuindo as amostras…">Gravando o avaliador de cada amostra e começando o CQ. A janela fecha sozinha quando terminar.</Espera>}
        <DialogFooter className="items-center gap-3 sm:justify-between">
          <span className={cn('inline-flex items-center gap-1.5 text-nota text-muted-foreground', erroPrevia && !calculando && 'text-alerta')}>
            {pergunta || !dados || !total
              ? ''
              : calculando
                ? (<><LoaderCircle className="size-3.5 animate-spin" aria-hidden />Calculando a divisão…</>)
                : (erroPrevia ??
                (!Object.keys(validos).length
                  ? 'Adicione ao menos um avaliador.'
                  : [Math.round(soma) !== total && `Os pesos somam ${num(Math.round(soma))} de ${num(total)}: o Feixe reparte na proporção.`, previa && (previa.movidas ? `${plural(previa.movidas, 'amostra muda', 'amostras mudam')} de mão.` : 'Nada muda com esta divisão.')].filter(Boolean).join(' ')))}
          </span>
          <div className="flex gap-2">
            <Button variant="outline" disabled={ocupado} onClick={() => fechar(false)}>
              Depois
            </Button>
            {!pergunta && (
              <Button onClick={distribuir} disabled={!previa || !previa.movidas || !!erroPrevia || calculando || ocupado}>
                <RotuloEstavel ocupado={ocupado} rotulo="Distribuir" rotuloOcupado="Distribuindo…" />
              </Button>
            )}
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
