import { useState } from 'react'
import { UserMinus, UserPlus } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import { Carregando, Colunas, Conteudo, Fichas, RotuloEstavel, Segmentado, Selo, Tabela } from '@/components/ds'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Switch } from '@/components/ui/switch'
import type { ListaSubEquipes, Pessoa, ResultadoFora, ResultadoPassar } from '@/lib/api'
import { useAvisar } from '@/lib/avisos'
import { contarLotes, lista, nomeCompleto, nomeCurto, num, parado, plural, quando } from '@/lib/formato'
import { href, navegar, useRota } from '@/lib/rotas'
import { useBaseOfflineLigada, useSessao } from '@/lib/sessao'
import { enviar, useApi } from '@/lib/useApi'
import { cn } from '@/lib/utils'
import { unidadeDe } from '../inicio/Inicio'
import { rotuloCurto, usePainel } from '../inicio/ResumoSupervisao'
import SubEquipes from './SubEquipes'

const PERFIL: Record<string, string> = { O: 'Operador', V: 'Avaliador', S: 'Supervisor', C: 'Consulta', I: 'Consulta' }

// "BC100:O, BC250:S" -> "Operador, Supervisor"
const perfis = (s: string) => [...new Set(s.split(',').map((x) => PERFIL[x.trim().split(':').pop() ?? ''] ?? x.trim()))].join(', ')

// Supervisão › Equipe: quem pode receber cargas, onde está e há quanto tempo não conclui. Quem está sem carga vem
// primeiro, depois quem está há mais tempo sem concluir. Quem tem perfil no SGBC mas não trabalha na equipe sai das
// escolhas por "Tirar da equipe" (D-194) e fica numa lista recolhida embaixo, de onde volta. Com a base offline
// ligada, a coluna "Modo Offline": o supervisor libera, pessoa por pessoa, quem usa o Modo Offline da barra do QGIS
// (trabalho numa pasta, em outro computador ou sem rede); tirar não impede quem já converteu de enviar as edições.
export default function Equipe() {
  const avisar = useAvisar()
  const { eu } = useSessao()
  const baseOffline = useBaseOfflineLigada()
  const rota = useRota()
  const { painel, lotes } = usePainel()
  const { dados: equipe, erro } = useApi<{ itens: Pessoa[] }>('/api/equipe?todos=1', ['carga', 'equipe', 'fila'])
  const [passar, setPassar] = useState<{ de: string; para: string } | null>(null)
  // Tirar da equipe: `para` diz o que fazer com as pendentes ('' ficam com a pessoa, '-' a atribuir, ou uma conta).
  const [tirar, setTirar] = useState<{ conta: string; para: string } | null>(null)
  const [verFora, setVerFora] = useState(false)
  const { dados: subs } = useApi<ListaSubEquipes>('/api/sub_equipes', ['equipe', 'fluxo'])
  const ver = rota.query.get('ver') === 'sub_equipes' ? 'sub_equipes' : 'pessoas'
  const [enviando, setEnviando] = useState(false)
  const p = painel.dados
  const ativa = rota.query.get('grupo') ?? 'todas'

  async function aplicar() {
    if (!passar || !equipe) return
    const para = passar.para === '-' ? null : passar.para
    const nome = nomeCurto(equipe.itens.find((y) => y.conta === para)?.nome)
    setEnviando(true)
    try {
      const r = await enviar<ResultadoPassar>('/api/equipe/passar', { de: passar.de, para })
      if (!para) avisar(`${plural(r.liberadas, 'carga ficou', 'cargas ficaram')} a atribuir.`)
      else
        avisar(
          [
            r.agora > 0 && `${plural(r.agora, 'carga passou', 'cargas passaram')} para ${nome} agora`,
            r.na_fila.length > 0 && `${lista(r.na_fila.map((f) => f.folha_revisao))} ${r.na_fila.length === 1 ? 'entrou' : 'entraram'} na fila de ${nome}`,
          ]
            .filter(Boolean)
            .join('; ') + '.',
        )
      setPassar(null)
    } catch (e) {
      avisar((e as Error).message, 'erro')
    } finally {
      setEnviando(false)
    }
  }

  async function marcar(x: Pessoa, fora: boolean, paraPendentes = '') {
    setEnviando(true)
    try {
      const partes: string[] = []
      if (fora && paraPendentes && x.pendentes > 0) {
        const para = paraPendentes === '-' ? null : paraPendentes
        const r = await enviar<ResultadoPassar>('/api/equipe/passar', { de: x.conta, para })
        const nome = nomeCurto(equipe?.itens.find((y) => y.conta === para)?.nome)
        if (!para) partes.push(`${plural(r.liberadas, 'carga ficou', 'cargas ficaram')} a atribuir`)
        else {
          if (r.agora > 0) partes.push(`${plural(r.agora, 'carga passou', 'cargas passaram')} para ${nome} agora`)
          if (r.na_fila.length > 0) partes.push(`${lista(r.na_fila.map((f) => f.folha_revisao))} ${r.na_fila.length === 1 ? 'entrou' : 'entraram'} na fila de ${nome}`)
        }
      }
      const r = await enviar<ResultadoFora>('/api/equipe/fora', { conta: x.conta, fora })
      const quem = nomeCurto(x.nome)
      if (!fora) avisar(`${quem} voltou para a equipe e pode receber cargas de novo.`)
      else {
        if (r.sairam_da_fila.length > 0) partes.push(`${lista(r.sairam_da_fila.map((f) => f.folha_revisao))} ${r.sairam_da_fila.length === 1 ? 'saiu' : 'saíram'} da fila`)
        if (!paraPendentes && x.pendentes > 0) partes.push(`as ${plural(x.pendentes, 'pendente continua', 'pendentes continuam')} com ${quem}`)
        avisar(`${quem} saiu da equipe${partes.length ? `: ${partes.join('; ')}` : ''}.`)
      }
      setTirar(null)
    } catch (e) {
      avisar((e as Error).message, 'erro')
    } finally {
      setEnviando(false)
    }
  }

  async function liberar(x: Pessoa, pode: boolean) {
    setEnviando(true)
    try {
      await enviar('/api/equipe/pode_offline', { conta: x.conta, pode })
      const quem = x.conta === eu?.conta ? 'Você' : nomeCurto(x.nome)
      avisar(pode ? `${quem} pode usar o Modo Offline.` : `${quem} não pode mais usar o Modo Offline.`)
    } catch (e) {
      avisar((e as Error).message, 'erro')
    } finally {
      setEnviando(false)
    }
  }

  if (!equipe || !p)
    return (
      <Conteudo>
        <Carregando erro={erro ?? painel.erro} />
      </Conteudo>
    )

  const doPainel = new Map(p.pessoas.map((x) => [x.conta, x]))
  const grupo = (c: string) => p.grupos.find((g) => g.chave === c)
  const nomeLote = (id: number) => lotes.dados?.itens.find((l) => l.id === id)?.folha_revisao ?? `#${id}`
  const contar = (ids: number[]) => contarLotes(ids.map((id) => ({ tipo: lotes.dados?.itens.find((l) => l.id === id)?.tipo })))
  const naEquipe = equipe.itens.filter((x) => !x.fora_da_equipe)
  // Pessoas | Sub-equipes (D-194).
  const abas = (
    <Segmentado
      rotulo="Equipe"
      ativa={ver}
      escolher={(id) => navegar(`supervisao/equipe${id === 'sub_equipes' ? '?ver=sub_equipes' : ''}`)}
      opcoes={[
        { id: 'pessoas', rotulo: 'Pessoas' },
        { id: 'sub_equipes', rotulo: 'Sub-equipes', contagem: subs ? num(subs.itens.length) : undefined },
      ]}
    />
  )
  if (ver === 'sub_equipes')
    return (
      <Conteudo>
        {abas}
        <SubEquipes equipe={naEquipe} />
      </Conteudo>
    )
  // Sub-equipes de cada pessoa, para a coluna da tabela.
  const subsDe = new Map<string, string[]>()
  for (const sub of subs?.itens ?? []) for (const x of sub.pessoas) subsDe.set(x.conta, [...(subsDe.get(x.conta) ?? []), sub.nome])
  const ordenar = (xs: Pessoa[]) =>
    xs
      .map((x) => ({ ...x, painel: doPainel.get(x.conta) }))
      .filter((x) => ativa === 'todas' || x.painel?.grupos.includes(ativa))
      .sort((a, b) => Number(a.pendentes > 0) - Number(b.pendentes > 0) || Number(!a.ultima) - Number(!b.ultima) || (a.ultima ?? '').localeCompare(b.ultima ?? '') || a.nome.localeCompare(b.nome))
  const linhas = ordenar(naEquipe)
  const foraLinhas = ordenar(equipe.itens.filter((x) => x.fora_da_equipe))
  const semCarga = linhas.filter((x) => !x.pendentes)
  const paradas = linhas.filter((x) => x.pendentes && parado(x.ultima))
  // "Pôr na fila…" abre o Pôr na fila da pessoa em Supervisão › Filas, quando há o que atribuir numa atividade que ela
  // faz: produção para todos, CQ para quem tem V ou S (S ⊃ V ⊃ O).
  const temProducao = p.grupos.some((g) => g.fase !== 'cq' && g.a_atribuir > 0)
  const temCq = p.grupos.some((g) => g.fase === 'cq' && g.a_atribuir > 0)
  const podeReceber = (x: Pessoa) => {
    const ps = x.perfis.split(',').map((y) => y.trim().split(':').pop())
    return temProducao || (temCq && (ps.includes('V') || ps.includes('S')))
  }
  // "CQ · Hidrografia (12 amostras)": no CQ, as pendentes são amostras; na produção, só a atividade, como antes.
  const ondeDe = (c: string, por: Record<string, number> | undefined) => {
    const g = grupo(c)
    if (!g) return c
    return g.fase === 'cq' && por?.[c] ? `${rotuloCurto(g)} (${plural(por[c], 'amostra', 'amostras')})` : rotuloCurto(g)
  }

  type Linha = (typeof linhas)[number]

  // Passar pendentes: os destinos são só quem está na equipe.
  const popoverPassar = (x: Linha) => (
    <Popover open={passar?.de === x.conta} onOpenChange={(v) => setPassar(v ? { de: x.conta, para: '' } : null)}>
      <PopoverTrigger asChild>
        <Button size="sm" variant="outline" className="min-w-0 flex-1">
          Passar pendentes…
        </Button>
      </PopoverTrigger>
      <PopoverContent>
        <div className="flex flex-col gap-1">
          <p className="font-semibold">Passar as {plural(x.pendentes, 'pendente', 'pendentes')}</p>
          <p className="text-nota text-muted-foreground">Um lote por pessoa: o que não couber agora entra na fila de quem recebe. As concluídas ficam com {nomeCurto(x.nome)}.</p>
        </div>
        <Select value={passar?.para ?? ''} onChange={(e) => passar && setPassar({ ...passar, para: e.target.value })} aria-label="Para quem">
          <option value="">Para quem?</option>
          <option value="-">Ninguém (a atribuir)</option>
          {naEquipe
            .filter((y) => y.conta !== x.conta)
            .map((y) => (
              <option key={y.conta} value={y.conta} title={nomeCompleto(y.nome, y.conta)}>
                {y.nome}
              </option>
            ))}
        </Select>
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={() => setPassar(null)}>
            Cancelar
          </Button>
          <Button size="sm" disabled={!passar?.para || enviando} onClick={aplicar}>
            <RotuloEstavel ocupado={enviando} rotulo="Passar" rotuloOcupado="Passando…" />
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )

  // Tirar da equipe: some das escolhas de quem recebe cargas e amostras; acesso, cargas e histórico ficam.
  const popoverTirar = (x: Linha) => (
    <Popover open={tirar?.conta === x.conta} onOpenChange={(v) => setTirar(v ? { conta: x.conta, para: '' } : null)}>
      <PopoverTrigger asChild>
        <Button size="icon-sm" variant="ghost" aria-label={`Tirar ${nomeCurto(x.nome)} da equipe`} title="Tirar da equipe">
          <UserMinus />
        </Button>
      </PopoverTrigger>
      <PopoverContent>
        <div className="flex flex-col gap-1">
          <p className="font-semibold">Tirar {nomeCurto(x.nome)} da equipe</p>
          <p className="text-nota text-muted-foreground">
            Sai das escolhas de quem recebe cargas e amostras{subsDe.get(x.conta) ? ` e das sugestões das sub-equipes (${subsDe.get(x.conta)!.join(', ')})` : ''}, e as folhas na fila dele saem da fila. Continua usando o Feixe com o perfil do SGBC, e o que fez fica no histórico. Volta quando você quiser, pela lista de quem está fora.
          </p>
        </div>
        {x.pendentes > 0 && (
          <Select value={tirar?.para ?? ''} onChange={(e) => tirar && setTirar({ ...tirar, para: e.target.value })} aria-label="As pendentes">
            <option value="">{`As ${plural(x.pendentes, 'pendente continua', 'pendentes continuam')} com ${nomeCurto(x.nome)}`}</option>
            <option value="-">Pendentes ficam a atribuir</option>
            {naEquipe
              .filter((y) => y.conta !== x.conta)
              .map((y) => (
                <option key={y.conta} value={y.conta} title={nomeCompleto(y.nome, y.conta)}>
                  Passar as pendentes para {y.nome}
                </option>
              ))}
          </Select>
        )}
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={() => setTirar(null)}>
            Cancelar
          </Button>
          <Button size="sm" disabled={enviando} onClick={() => marcar(x, true, tirar?.para ?? '')}>
            <RotuloEstavel ocupado={enviando} rotulo="Tirar da equipe" rotuloOcupado="Tirando…" />
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )

  const linha = (x: Linha, fora: boolean) => {
    const alerta = !fora && x.pendentes > 0 && parado(x.ultima)
    const onde = x.painel?.grupos.map((c) => ondeDe(c, x.painel?.por_grupo)) ?? []
    const folhas = x.painel?.lotes ?? []
    const textoOnde = `${lista(onde)}${folhas.length > 0 ? ` · ${folhas.length <= 2 ? lista(folhas.map(nomeLote)) : contar(folhas)}` : ''}`
    const trazer = (
      <Button size="sm" variant="outline" className="min-w-0 flex-1" disabled={enviando} onClick={() => marcar(x, false)}>
        Trazer de volta
      </Button>
    )
    return (
      <tr key={x.conta} className={fora ? 'text-muted-foreground' : undefined}>
        {/* Nome quebra a linha em vez de cortar; a conta embaixo separa nomes parecidos, e o hover dá o nome completo. */}
        <td className="break-words" title={nomeCompleto(x.nome, x.conta)}>
          <div className="font-medium">
            {nomeCurto(x.nome ?? x.conta)}
            {x.conta === eu?.conta ? ' (você)' : ''}
          </div>
          {x.nome && x.conta !== x.nome && <div className="text-rodape text-muted-foreground tab">{x.conta}</div>}
        </td>
        <td className="break-words text-muted-foreground">{perfis(x.perfis)}</td>
        <td className="break-words">
          {subsDe.get(x.conta) ? <span className={cn(fora && 'line-through')}>{subsDe.get(x.conta)!.join(', ')}</span> : <span className="text-muted-foreground">—</span>}
        </td>
        <td className="truncate" title={x.pendentes ? textoOnde : undefined}>
          {x.pendentes ? (
            <>
              {lista(onde)}
              {folhas.length > 0 && <span className="text-muted-foreground"> · {folhas.length <= 2 ? lista(folhas.map(nomeLote)) : contar(folhas)}</span>}
            </>
          ) : fora ? (
            '—'
          ) : (
            <Selo tom="alerta">sem carga</Selo>
          )}
        </td>
        <td className="tab text-right">{num(x.pendentes)}</td>
        <td className="tab text-right">{num(x.painel?.concluidas_7d ?? 0)}</td>
        <td className={cn('truncate', alerta && 'font-semibold text-alerta')}>{quando(x.ultima)}</td>
        {baseOffline && (
          <td>
            <Switch
              checked={!!x.pode_offline}
              disabled={enviando}
              onCheckedChange={(v) => liberar(x, v)}
              aria-label={`${nomeCurto(x.nome ?? x.conta)} pode usar o Modo Offline`}
              title="Pode usar o Modo Offline"
            />
          </td>
        )}
        <td>
          <div className="flex items-center justify-end gap-1">
            {fora ? (
              <>
                {x.pendentes > 0 && popoverPassar(x)}
                {x.pendentes > 0 ? (
                  <Button size="icon-sm" variant="ghost" disabled={enviando} onClick={() => marcar(x, false)} aria-label={`Trazer ${nomeCurto(x.nome)} de volta`} title="Trazer de volta">
                    <UserPlus />
                  </Button>
                ) : (
                  trazer
                )}
              </>
            ) : (
              <>
                {x.pendentes ? (
                  popoverPassar(x)
                ) : podeReceber(x) ? (
                  <Button size="sm" variant="outline" className="min-w-0 flex-1" asChild>
                    <a href={href('supervisao/filas', { pessoa: x.conta })}>Pôr na fila…</a>
                  </Button>
                ) : (
                  <span className="flex-1" />
                )}
                {popoverTirar(x)}
              </>
            )}
          </div>
        </td>
      </tr>
    )
  }

  const cabecalho = (
    <>
      <Colunas larguras={[190, 110, 120, undefined, 88, 88, 150, ...(baseOffline ? [96] : []), 200]} />
      <thead>
        <tr>
          <th>Pessoa</th>
          <th>Perfil no SGBC</th>
          <th>Sub-equipes</th>
          <th>Onde está</th>
          <th className="text-right">Pendentes</th>
          <th className="text-right whitespace-nowrap">Em 7 dias</th>
          <th>Última conclusão</th>
          {baseOffline && <th className="whitespace-normal">Modo Offline</th>}
          <th />
        </tr>
      </thead>
    </>
  )

  return (
    <Conteudo>
      {abas}
      <Fichas
        rotulo="Atividade em produção"
        ativa={ativa}
        escolher={(id) => navegar(`supervisao/equipe${id === 'todas' ? '' : `?grupo=${id}`}`)}
        fichas={[...p.grupos.map((g) => ({ id: g.chave, rotulo: g.rotulo })), { id: 'todas', rotulo: 'Todas as atividades', todas: true }]}
      />
      <p className="min-h-12 max-w-[880px] text-lede text-texto-2 [&_b]:font-semibold [&_b]:text-foreground">
        {ativa === 'todas' ? (
          <>
            <b>{plural(linhas.length, 'pessoa pode', 'pessoas podem')}</b> receber cargas {unidadeDe(eu?.uf).replace(/^Na /, 'na ')}.{' '}
          </>
        ) : (
          <>
            <b>{plural(linhas.length, 'pessoa', 'pessoas')}</b> com carga em {grupo(ativa)?.rotulo}.{' '}
          </>
        )}
        {ativa === 'todas' && (
          <>
            <b>{num(linhas.length - semCarga.length)}</b> {linhas.length - semCarga.length === 1 ? 'tem' : 'têm'} cargas pendentes
            {semCarga.length > 0 && semCarga.length <= 3 && (
              <>
                ; <b title={semCarga.map((x) => nomeCompleto(x.nome, x.conta)).join(', ')}>{lista(semCarga.map((x) => nomeCurto(x.nome)))}</b> {semCarga.length === 1 ? 'está' : 'estão'} sem nenhuma
              </>
            )}
            {semCarga.length > 3 && <>; {plural(semCarga.length, 'está sem nenhuma', 'estão sem nenhuma')}</>}.{' '}
          </>
        )}
        {paradas.length > 0 && (
          <>
            <b>{plural(paradas.length, 'pessoa', 'pessoas')}</b> com carga {paradas.length === 1 ? 'não conclui' : 'não concluem'} há mais de 7 dias.
          </>
        )}
      </p>

      <Tabela fixa largura={baseOffline ? 1196 : 1100}>
        {cabecalho}
        <tbody>{linhas.map((x) => linha(x, false))}</tbody>
      </Tabela>
      {foraLinhas.length > 0 && (
        <div className="flex flex-col gap-2">
          <Button size="sm" variant="ghost" className="w-fit" onClick={() => setVerFora(!verFora)} aria-expanded={verFora}>
            {verFora ? 'Esconder quem está fora da equipe' : `Mostrar quem está fora da equipe (${num(foraLinhas.length)})`}
          </Button>
          {verFora && (
            <Tabela fixa largura={baseOffline ? 1196 : 1100}>
              {cabecalho}
              <tbody>{foraLinhas.map((x) => linha(x, true))}</tbody>
            </Tabela>
          )}
        </div>
      )}
      <p className="text-nota text-muted-foreground">
        Ordem: quem está sem carga, depois quem está há mais tempo sem concluir e, por último, quem ainda não concluiu nenhuma. Quem pode receber cargas: conta ativa, lotação da UF e perfil de execução (O, V ou S) no SGBC; acertos de perfil se fazem lá. Quem tem perfil mas não trabalha na equipe sai das escolhas por "Tirar da equipe" e continua usando o Feixe com o que já tem. No CQ, as pendentes do avaliador são amostras. "Passar pendentes" muda só as pendentes; as concluídas ficam com quem fez.
      </p>
    </Conteudo>
  )
}
