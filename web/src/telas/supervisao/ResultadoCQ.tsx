import { useEffect, useState } from 'react'
import { Pie, PieChart } from 'recharts'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { COR, Espera, Nota, RotuloEstavel, Selo, type Tom } from '@/components/ds'
import type { DecisaoCQ, ItemDecisaoCQ, ResultadoCQ, ResultadoDecisaoCQ, ResultadoPlano } from '@/lib/api'
import { textoAndamento, useAndamento } from '@/lib/andamento'
import { useAvisar } from '@/lib/avisos'
import { lista, num, plural } from '@/lib/formato'
import { enviar } from '@/lib/useApi'
import { cn } from '@/lib/utils'
import { comCargas, resumoPreparo } from '../folhas/preparo'

const pc = (x: number) => `${x.toLocaleString('pt-BR', { maximumFractionDigits: 1 })}%`

// Resultado da passagem de CQ, como o supervisor lê: o rótulo e a cor (com a palavra, nunca só a cor).
export const RESULTADO: Record<ResultadoCQ, { rotulo: string; tom: Tom }> = {
  aprovado: { rotulo: 'Aprovada', tom: 'info' },
  reprovado: { rotulo: 'Reprovada', tom: 'alerta' },
  pendente: { rotulo: 'Em avaliação', tom: 'neutro' },
  sem_ac: { rotulo: 'Sem Ac no plano', tom: 'alerta' },
  sem_planos: { rotulo: 'Sem planos', tom: 'neutro' },
}

// Destaque pelo Ac (D-193), a régua que aprova ou reprova: vermelho quando os não conformes passaram do aceito,
// âmbar no limite (um não conforme a mais reprovaria). Plano sem Ac (convertido sem a régua) cai na fração crítica
// (D-62), como antes. Sem não conformes, sem destaque.
export type Faixa = 'acima' | 'no_limite'
export const FAIXA: Record<Faixa, { rotulo: string; tom: Tom; texto: string; fundo: string }> = {
  acima: { rotulo: 'Passou do aceito', tom: 'perigo', texto: 'text-perigo', fundo: 'bg-perigo-suave' },
  no_limite: { rotulo: 'No limite', tom: 'alerta', texto: 'text-alerta', fundo: 'bg-alerta-suave' },
}

export function faixaPlano(p: ResultadoPlano): Faixa | null {
  if (p.nao_conformes <= 0) return null
  if (p.ac != null) return p.nao_conformes > p.ac ? 'acima' : p.nao_conformes === p.ac ? 'no_limite' : null
  const { observado, fracao_critica: fc } = p.conformidade
  if (observado == null || fc == null) return null
  return observado > fc ? 'acima' : 'no_limite'
}

// A régua de um plano em uma linha: "N=112 células · nível II, letra F · 20 amostras · LQA 4%".
export function reguaPlano(p: ResultadoPlano) {
  const partes = [
    p.N != null && `N=${num(p.N)} ${p.N === 1 ? 'célula' : 'células'}`,
    (p.nivel || p.letra) && [p.nivel && `nível ${p.nivel}`, p.letra && `letra ${p.letra}`].filter(Boolean).join(', '),
    `${num(p.n)} ${p.n === 1 ? 'amostra' : 'amostras'}`,
    p.lqa != null && `LQA ${pc(p.lqa)}`,
  ]
  return partes.filter(Boolean).join(' · ')
}

// A conta do resultado: "2 não conformes em 20 > Ac 1 (reprova a partir de 2)".
export function contaPlano(p: ResultadoPlano) {
  if (p.ac == null) return 'o plano não tem Ac: o Feixe não tem a régua'
  const nc = `${num(p.nao_conformes)} ${p.nao_conformes === 1 ? 'não conforme' : 'não conformes'}`
  const em = p.faltam ? `${nc} em ${num(p.avaliadas)} de ${num(p.amostras)} avaliadas` : `${nc} em ${num(p.amostras)}`
  if (p.nao_conformes > p.ac) return `${em} > Ac ${p.ac} (reprova a partir de ${p.ac + 1})`
  if (p.nao_conformes === p.ac && p.ac > 0) return `${em} ≤ Ac ${p.ac} (um a mais reprovaria)`
  return `${em} ≤ Ac ${p.ac}`
}

// A pior faixa entre os planos (elementos) de uma folha.
export function faixaFolha(planos: ResultadoPlano[]): Faixa | null {
  const faixas = planos.map(faixaPlano)
  return faixas.includes('acima') ? 'acima' : faixas.includes('no_limite') ? 'no_limite' : null
}

export function SeloResultado({ resultado }: { resultado: ResultadoCQ }) {
  const r = RESULTADO[resultado]
  return <Selo tom={r.tom}>{r.rotulo}</Selo>
}

// Velocímetro do nível de conformidade (D-62): meia-lua de 0 ao fim da escala, com a faixa até a fração crítica
// (dentro) e a de cima (acima), e o arco do percentual observado por dentro. A leitura em texto vem ao lado; o desenho
// é decorativo para o leitor de tela (a leitura é o rótulo).
export function Velocimetro({ observado, fracao, tamanho = 112 }: { observado: number | null; fracao: number | null; tamanho?: number }) {
  const fc = fracao ?? null
  const escala = Math.min(100, Math.max(fc != null ? fc * 2 : 10, (observado ?? 0) * 1.25, 1))
  const faixas =
    fc != null
      ? [
          { nome: 'dentro', valor: fc, fill: 'var(--aco-claro)' },
          { nome: 'acima', valor: Math.max(escala - fc, 0), fill: COR.alertaFundo },
        ]
      : [{ nome: 'escala', valor: escala, fill: COR.vazio }]
  const v = Math.min(observado ?? 0, escala)
  const acima = fc != null && observado != null && observado > fc
  const arco = [
    { nome: 'observado', valor: v, fill: acima ? COR.naoConforme : COR.concluida },
    { nome: 'resto', valor: escala - v, fill: 'transparent' },
  ]
  const alto = tamanho / 2 + 6
  const r = tamanho / 2 - 2
  return (
    <div aria-hidden className="relative shrink-0" style={{ width: tamanho, height: alto }}>
      <PieChart width={tamanho} height={alto} margin={{ top: 0, right: 0, bottom: 0, left: 0 }}>
        <Pie data={faixas} dataKey="valor" cx="50%" cy={tamanho / 2} startAngle={180} endAngle={0} innerRadius={r - 7} outerRadius={r} stroke="var(--card)" strokeWidth={2} isAnimationActive={false} />
        <Pie data={arco} dataKey="valor" cx="50%" cy={tamanho / 2} startAngle={180} endAngle={0} innerRadius={r - 19} outerRadius={r - 10} stroke="none" cornerRadius={4} isAnimationActive={false} />
      </PieChart>
      <span className="tab absolute inset-x-0 bottom-0 text-center text-titulo-3 leading-none font-semibold">{observado == null ? '—' : pc(observado)}</span>
    </div>
  )
}

// Um elemento do resultado: o velocímetro e, ao lado, a frase do plano e a leitura do nível de conformidade.
export function ElementoCQ({ p, compacto = false }: { p: ResultadoPlano; compacto?: boolean }) {
  const c = p.conformidade
  const faixa = faixaPlano(p)
  return (
    <div className="flex items-center gap-3" role="group" aria-label={c.leitura}>
      <Velocimetro observado={c.observado} fracao={c.fracao_critica} tamanho={compacto ? 88 : 112} />
      <div className="flex min-w-0 flex-col gap-0.5 text-nota">
        <span className={cn('font-medium', faixa && FAIXA[faixa].texto)}>
          {p.frase}
        </span>
        <span className="text-texto-2">{contaPlano(p)}</span>
        <span className="text-muted-foreground">{reguaPlano(p)}</span>
        <span className="text-muted-foreground">
          {c.observado == null
            ? 'nenhuma amostra avaliada ainda'
            : `${pc(c.observado)} de não conformes nas ${num(p.avaliadas)} avaliadas · fração crítica ${c.fracao_critica == null ? 'não gravada no plano' : pc(c.fracao_critica)}${c.situacao === 'acima' ? ' · acima' : c.situacao === 'dentro' ? ' · dentro' : ''}`}
        </span>
      </div>
    </div>
  )
}

// Um elemento na linha da folha (D-193): não conformes contra o Ac do plano, vermelho quando passou do aceito, âmbar
// no limite; o nome e a conta inteira no title.
export function ChipElemento({ p }: { p: ResultadoPlano }) {
  const faixa = faixaPlano(p)
  const nome = p.elemento ?? p.atividade
  return (
    <span title={`${p.frase}\n${contaPlano(p)}`} className={cn('flex min-w-0 flex-col rounded-md px-2 py-1 text-nota', faixa ? `${FAIXA[faixa].fundo} ${FAIXA[faixa].texto}` : 'bg-preenchimento-2')}>
      <span className={cn('truncate text-legenda', !faixa && 'text-muted-foreground')}>{nome}</span>
      <span className="tab truncate">
        <b>{num(p.nao_conformes)}</b> de {num(p.faltam ? p.avaliadas : p.amostras)} · até {p.ac ?? '—'}
      </span>
    </span>
  )
}

// O veredito da folha em palavras: onde passou do aceito (e quanto), onde está no limite, ou que está dentro.
export function veredito(planos: ResultadoPlano[]) {
  const nome = (p: ResultadoPlano) => p.elemento ?? p.atividade
  const acima = planos.filter((p) => faixaPlano(p) === 'acima').sort((a, b) => excesso(b) - excesso(a))
  if (acima.length) return `Passou do aceito em ${lista(acima.map((p) => `${nome(p)} (${num(p.nao_conformes)})`))}`
  const limite = planos.filter((p) => faixaPlano(p) === 'no_limite')
  if (limite.length) return `No limite em ${lista(limite.map(nome))}`
  if (planos.some((p) => p.ac == null && p.nao_conformes > 0)) return 'Sem Ac no plano: confira os não conformes'
  return planos.some((p) => p.nao_conformes > 0) ? 'Dentro do aceito' : 'Sem não conformes'
}

export const excesso = (p: ResultadoPlano) => (p.ac == null ? 0 : p.nao_conformes - p.ac)

const folhas = (xs: ItemDecisaoCQ[]) => (xs.length <= 8 ? lista(xs.map((i) => i.folha_revisao)) : `${lista(xs.slice(0, 6).map((i) => i.folha_revisao))} e mais ${num(xs.length - 6)}`)

// Aprovar ou Nova revisão no CQ (D4), em uma ou várias folhas, com prévia, observação opcional e o aviso explícito
// quando se aprova uma folha reprovada. Aprovar conclui o CQ e abre a etapa seguinte; Nova revisão conclui o CQ como
// reprovada e abre a revisão seguinte (folha-N+1), às cegas ou com as correções a fazer (D-66). Depois, o Distribuir.
export function DecidirCQ({
  lotes,
  decisao,
  observacao = '',
  fechar,
}: {
  lotes: number[]
  decisao: DecisaoCQ | null
  observacao?: string
  // `etapas`: as passagens que a decisão abriu (com cargas), para o Distribuir mostrar só elas.
  fechar: (abertas?: number[], etapas?: number[]) => void
}) {
  const avisar = useAvisar()
  const [itens, setItens] = useState<ItemDecisaoCQ[] | null>(null)
  const [obs, setObs] = useState('')
  const [forcar, setForcar] = useState(false)
  const [expor, setExpor] = useState(false)
  const [ocupado, setOcupado] = useState(false)
  // A prévia que falhou não fica "Conferindo…" para sempre: mostra o erro e deixa tentar de novo.
  const [erroPrevia, setErroPrevia] = useState<string | null>(null)
  const [tentativa, setTentativa] = useState(0)
  const { andamento, comecar, terminar } = useAndamento()
  const aberto = lotes.length > 0 && decisao !== null
  // A prévia depende do que foi escolhido, não da identidade do array: quem chama passa `[...marcadas]`, um array novo
  // a cada render, e cada evento SSE (`lote`) re-renderiza a tela. Sem a chave, a prévia zerava e voltava ao banco em
  // laço: o diálogo piscava e o botão de confirmar ficava desabilitado quase o tempo todo.
  const chave = aberto ? `${decisao}:${[...lotes].sort((a, b) => a - b).join(',')}` : ''

  useEffect(() => {
    if (!chave) return
    let valida = true
    setItens(null)
    setErroPrevia(null)
    setObs(observacao)
    setForcar(false)
    setExpor(false)
    enviar<{ itens: ItemDecisaoCQ[] }>('/api/lotes/cq_decisao', { lotes, decisao, previa: true })
      .then((r) => valida && setItens(r.itens))
      .catch((e) => valida && setErroPrevia((e as Error).message))
    return () => {
      valida = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chave, tentativa])

  const validos = (itens ?? []).filter((i) => !i.erro)
  const recusados = (itens ?? []).filter((i) => i.erro)
  const reprovadas = validos.filter((i) => i.resultado === 'reprovado')
  const aprovar = decisao === 'aprovar'
  const pedeConfirmacao = aprovar && reprovadas.length > 0
  const destino = [...new Set(validos.map((i) => i.proxima).filter((x): x is string => !!x))]

  async function confirmar() {
    setOcupado(true)
    const pedido = comecar()
    try {
      const r = await enviar<ResultadoDecisaoCQ>('/api/lotes/cq_decisao', { lotes: validos.map((i) => i.id_lote), decisao, observacao: obs, previa: false, forcar, expor_ocorrencias: expor, pedido })
      const feito = aprovar ? 'aprovado' : 'com nova revisão'
      const etapas = lista([...new Set(r.abertas.map((a) => a.etapa))])
      avisar([r.decididas.length && `${plural(r.decididas.length, `lote ${feito}`, `lotes ${aprovar ? 'aprovados' : 'com nova revisão'}`)} no CQ.`, r.abertas.length && `${etapas} aberta.`, resumoPreparo(r.preparo)].filter(Boolean).join(' '))
      r.erros.forEach((e) => avisar(e.erro, 'erro'))
      const prontas = comCargas(r.preparo)
      const andam = r.abertas.filter((a) => prontas.has(a.id_lote_etapa))
      fechar(andam.map((a) => a.id_lote), andam.map((a) => a.id_lote_etapa))
    } catch (e) {
      avisar((e as Error).message, 'erro')
    } finally {
      setOcupado(false)
      terminar()
    }
  }

  const espera = textoAndamento(andamento, validos.length, aprovar ? 'Aprovando' : 'Abrindo a nova revisão', ['lote', 'lotes'])
  // Enquanto confere, conta os marcados (não "0 lotes"); depois, os que andam.
  const nRotulo = itens ? validos.length : lotes.length
  const rotulo = aprovar ? `Aprovar ${plural(nRotulo, 'lote', 'lotes')}` : `Abrir nova revisão em ${plural(nRotulo, 'lote', 'lotes')}`
  return (
    <Dialog open={aberto} onOpenChange={(v) => !v && !ocupado && fechar()}>
      <DialogContent className="max-w-2xl" travado={ocupado}>
        <DialogHeader>
          <DialogTitle>{aprovar ? 'Aprovar no CQ' : 'Nova revisão'}</DialogTitle>
          <DialogDescription>
            {aprovar
              ? `Conclui o CQ como aprovada${destino.length ? ` e abre ${lista(destino)}` : ''}. As cargas da etapa nova saem na hora, e a distribuição abre em seguida.`
              : `Conclui o CQ como reprovada e abre ${destino.length ? lista(destino) : 'a revisão'} na revisão seguinte, com as cargas pela grade. A distribuição sugere outra pessoa que não quem fez a revisão avaliada.`}
          </DialogDescription>
        </DialogHeader>
        {!itens && erroPrevia && (
          <Nota tom="perigo" titulo="Não deu para conferir os lotes" acao={<Button size="sm" variant="outline" onClick={() => setTentativa((n) => n + 1)}>Tentar de novo</Button>}>
            {erroPrevia}
          </Nota>
        )}
        {!itens && !erroPrevia && (
          <div className="flex min-h-[200px] flex-col justify-center">
            <Espera titulo={`Conferindo ${plural(lotes.length, 'lote', 'lotes')}…`}>O que acontece em cada um aparece aqui, com o resultado do CQ.</Espera>
          </div>
        )}
        {itens && (
          <div className="flex max-h-[50vh] min-h-[200px] flex-col gap-2.5 overflow-auto">
            {validos.map((i) => (
              <div key={i.id_lote} className="flex flex-col gap-1 rounded-xl bg-preenchimento-2 px-4 py-3">
                <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                  <b className="tab">{i.folha_revisao}</b>
                  <SeloResultado resultado={i.resultado} />
                  <span className="ml-auto text-nota">
                    {aprovar ? (
                      i.proxima ? (
                        <>
                          abre <b className="text-primary">{i.proxima}</b>
                        </>
                      ) : (
                        'última etapa do fluxo: só conclui'
                      )
                    ) : (
                      <>
                        abre <b className="text-primary">{i.proxima}</b> como <b className="tab">{i.nova_folha}</b>
                      </>
                    )}
                  </span>
                </div>
                {i.frase && <span className="text-nota text-texto-2">{i.frase}</span>}
                {!aprovar && i.autores.length > 0 && <span className="text-rodape text-muted-foreground">Revisão avaliada feita por {lista(i.autores)}: a sugestão do Distribuir será outra pessoa.</span>}
                {i.aviso && (
                  <span className="text-rodape text-alerta">
                    {i.aviso}
                  </span>
                )}
              </div>
            ))}
            {recusados.length > 0 && (
              <div className="text-nota">
                <b>Não {recusados.length === 1 ? 'anda' : 'andam'}:</b>
                <ul className="mt-1 list-disc pl-5 text-muted-foreground">
                  {recusados.map((i) => (
                    <li key={i.id_lote}>
                      <span className="tab text-foreground">{i.folha_revisao}</span>: {i.erro}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
        {ocupado && (
          <Espera titulo={espera.titulo} feitos={espera.feitos} total={espera.total}>
            Cada lote é gravado no banco e, no fim, as cargas da etapa nova saem pela grade: com muitos lotes, pode levar alguns minutos. Esta janela fecha sozinha quando terminar, e a distribuição abre em seguida.
          </Espera>
        )}
        {/* Enquanto confere, o campo já está lá: o diálogo não cresce quando a prévia chega. */}
        {!ocupado && (!itens || validos.length > 0) && (
          <div className="flex flex-col gap-2.5">
            {pedeConfirmacao && (
              <label className="flex items-start gap-2 rounded-xl bg-alerta-suave px-4 py-3 text-nota text-foreground">
                <input type="checkbox" className="mt-0.5" checked={forcar} onChange={(e) => setForcar(e.target.checked)} />
                <span>
                  <b>Aprovar mesmo reprovado{reprovadas.length > 1 ? 's' : ''} no CQ</b> ({folhas(reprovadas)}): os não conformes passaram do aceito. A decisão é sua e fica no histórico com o resultado e a sua observação.
                </span>
              </label>
            )}
            {!aprovar && (
              <label className="flex items-start gap-2">
                <input type="checkbox" className="mt-1" checked={expor} onChange={(e) => setExpor(e.target.checked)} />
                <span>
                  Incluir as correções a serem feitas
                  <span className="block text-rodape text-muted-foreground">Mostra a quem fizer a revisão as ocorrências do CQ. Sem isso, a revisão é às cegas.</span>
                </span>
              </label>
            )}
            <label className="flex flex-col gap-1.5 text-nota text-texto-2">
              Observação (opcional; o resultado por elemento vai para o histórico de cada lote de todo jeito)
              <Textarea rows={2} value={obs} onChange={(e) => setObs(e.target.value)} placeholder={aprovar ? 'Ex.: dentro do aceito, segue para a correção de inspeção' : 'Ex.: comissão acima do aceito, revisar o lote todo'} className="text-foreground" />
            </label>
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" disabled={ocupado} onClick={() => fechar()}>
            Cancelar
          </Button>
          <Button disabled={!validos.length || ocupado || (pedeConfirmacao && !forcar)} onClick={confirmar}>
            <RotuloEstavel ocupado={ocupado} rotulo={rotulo} rotuloOcupado="Gravando…" />
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
