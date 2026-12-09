import { useState } from 'react'
import { ArrowDown, ArrowUp, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import { Bloco, Carregando, Colunas, Conteudo, NomePessoa, Selo, Tabela, TituloBloco } from '@/components/ds'
import type { Filas as TFilas, ItemFila, Pessoa } from '@/lib/api'
import { useAvisar } from '@/lib/avisos'
import { contarLotes, dataHora, nomeCurto, num, plural } from '@/lib/formato'
import { href } from '@/lib/rotas'
import { useSessao } from '@/lib/sessao'
import { enviar, useApi } from '@/lib/useApi'
import { cn } from '@/lib/utils'
import { rotuloCurto, usePainel } from '../inicio/ResumoSupervisao'

type Candidata = { id_lote_etapa: number; id_lote: number; tipo: string; rotulo: string; a_atribuir: number }

// Supervisão › Filas (B8, D-106): a fila de folhas de cada pessoa. Quando a pessoa conclui a última carga pendente que
// tem, o Feixe atribui a ela as cargas a atribuir da primeira folha da fila. Ninguém fica com várias folhas abertas e
// ninguém fica parado. A fila tem uma trilha por atividade de CQ (por tema) e uma da produção (D-210): cada trilha tem a
// sua ordem, reordena só entre si e anda sozinha.
export default function Filas() {
  const avisar = useAvisar()
  const { eu } = useSessao()
  const { painel, lotes } = usePainel()
  const { dados: filas, erro, recarregar } = useApi<TFilas>('/api/filas', ['fila', 'lote', 'carga'])
  const { dados: equipe } = useApi<{ itens: Pessoa[] }>('/api/equipe', ['carga', 'fila', 'equipe'])
  const [ocupado, setOcupado] = useState(false)

  if (!filas || !equipe || !painel.dados || !lotes.dados)
    return (
      <Conteudo>
        <Carregando erro={erro ?? painel.erro ?? lotes.erro} />
      </Conteudo>
    )

  const p = painel.dados
  const aAtribuir = new Map(p.lotes.map((l) => [l.id_lote, l.a_atribuir]))
  const naFila = new Set(filas.itens.map((i) => i.id_lote_etapa))
  const candidatas: Candidata[] = lotes.dados.itens
    .filter((l) => ['pendente', 'em_andamento'].includes(l.situacao ?? '') && l.id_lote_etapa_atual && !naFila.has(l.id_lote_etapa_atual) && (aAtribuir.get(l.id) ?? 0) > 0)
    .map((l) => ({ id_lote_etapa: l.id_lote_etapa_atual!, id_lote: l.id, tipo: l.tipo, rotulo: `${l.folha_revisao} · ${l.tema} · ${l.etapa}`, a_atribuir: aAtribuir.get(l.id) ?? 0 }))
  const nomeLote = (id: number) => lotes.dados!.itens.find((l) => l.id === id)?.folha_revisao ?? `#${id}`
  const tipoLote = (id: number) => lotes.dados!.itens.find((l) => l.id === id)?.tipo
  const grupo = (c: string) => p.grupos.find((g) => g.chave === c)
  const doPainel = new Map(p.pessoas.map((x) => [x.conta, x]))
  // Na ordem do servidor: produção primeiro, depois o CQ por tema, e a ordem dentro de cada trilha.
  const filaDe = (conta: string) => filas.itens.filter((i) => i.responsavel === conta)
  const trilhasDe = (conta: string) => {
    const t = new Map<string, ItemFila[]>()
    for (const i of filaDe(conta)) t.set(i.trilha, [...(t.get(i.trilha) ?? []), i])
    return [...t.values()]
  }
  const pessoas = [...equipe.itens].sort(
    (a, b) => Number(a.pendentes > 0) - Number(b.pendentes > 0) || Number(filaDe(b.conta).length > 0) - Number(filaDe(a.conta).length > 0) || a.nome.localeCompare(b.nome),
  )
  const paradas = pessoas.filter((x) => !x.pendentes && !filaDe(x.conta).length)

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

  const adicionar = (pessoa: Pessoa, c: Candidata) =>
    rodar(
      () => enviar<{ atribuida: { folha_revisao: string; atribuidas: number } | null; fora_da_sub_equipe: string | null }>('/api/filas', { responsavel: pessoa.conta, id_lote_etapa: c.id_lote_etapa }),
      (r) => {
        const { atribuida: a, fora_da_sub_equipe: sub } = r as { atribuida: { folha_revisao: string; atribuidas: number } | null; fora_da_sub_equipe: string | null }
        // Fora da sub-equipe da etapa (D-194) entra do mesmo jeito: só o aviso.
        const aviso = sub ? ` ${nomeCurto(pessoa.nome)} não é da sub-equipe ${sub}, que faz esta etapa.` : ''
        return a
          ? `${nomeCurto(pessoa.nome)} estava sem carga nesta atividade: ${c.tipo === 'folha' ? 'a' : 'o'} ${a.folha_revisao} já foi ${c.tipo === 'folha' ? 'atribuída' : 'atribuído'} (${num(a.atribuidas)} cargas).${aviso}`
          : `${c.rotulo.split(' · ')[0]} na fila de ${nomeCurto(pessoa.nome)}.${aviso}`
      },
    )
  // `fila` é uma trilha: a nova ordem vale só entre os lotes dela.
  const mover = (fila: ItemFila[], i: number, d: -1 | 1) => {
    const ids = fila.map((x) => x.id)
    ;[ids[i], ids[i + d]] = [ids[i + d], ids[i]]
    return rodar(() => enviar('/api/filas/ordem', { responsavel: fila[0].responsavel, ids }, 'PUT'))
  }
  const tirar = (item: ItemFila) => rodar(() => enviar(`/api/filas/${item.id}`, undefined, 'DELETE'), () => `${item.folha_revisao} saiu da fila.`)

  return (
    <Conteudo>
      <p className="max-w-[880px] text-lede text-texto-2 [&_b]:font-semibold [&_b]:text-foreground">
        Quando a pessoa conclui a última carga pendente que tem numa atividade, o Feixe atribui a ela o primeiro lote da fila dessa atividade. Cada atividade de CQ tem a sua fila, e a produção tem outra: cada uma com a sua ordem, andando sem esperar as outras. Ninguém fica com vários lotes abertos na mesma atividade e ninguém fica parado.{' '}
        {paradas.length > 0 && (
          <>
            <b className="text-alerta">{plural(paradas.length, 'pessoa está', 'pessoas estão')}</b> sem carga e sem fila; quem está sem carga recebe na hora o lote que você puser na fila.
          </>
        )}
      </p>

      <Tabela fixa largura={900}>
          <Colunas larguras={['26%', '24%', undefined]} />
          <thead>
            <tr>
              <th>Pessoa</th>
              <th>Agora</th>
              <th>Fila por atividade (a próxima primeiro)</th>
            </tr>
          </thead>
          <tbody>
            {pessoas.map((x) => {
              const fila = filaDe(x.conta)
              const trilhas = trilhasDe(x.conta)
              const agora = doPainel.get(x.conta)
              return (
                <tr key={x.conta} className="[&>td]:align-top">
                  <td className="truncate font-medium">
                    <NomePessoa nome={x.nome} conta={x.conta} />
                    {x.conta === eu?.conta ? ' (você)' : ''}
                  </td>
                  <td>
                    {x.pendentes ? (
                      <>
                        {num(x.pendentes)} pendentes
                        {agora && (
                          <span className="block text-nota text-muted-foreground">
                            {agora.grupos.map((c) => (grupo(c) ? rotuloCurto(grupo(c)!) : c)).join(', ')}
                            {agora.lotes.length ? ` · ${agora.lotes.length <= 2 ? agora.lotes.map(nomeLote).join(', ') : contarLotes(agora.lotes.map((id) => ({ tipo: tipoLote(id) })))}` : ''}
                          </span>
                        )}
                      </>
                    ) : (
                      <Selo tom="alerta">sem carga</Selo>
                    )}
                  </td>
                  <td>
                    <div className="flex flex-col gap-2.5">
                      {trilhas.map((trilha) => (
                        <div key={trilha[0].trilha} className="flex flex-col gap-1">
                          <span className="text-rodape font-semibold uppercase tracking-wide text-muted-foreground">{trilha[0].trilha_rotulo}</span>
                          <ol className="flex flex-col gap-1.5">
                            {trilha.map((item, i) => (
                              <li key={item.id} className="flex flex-wrap items-center gap-2">
                                <span className="grid size-5 place-items-center rounded-full bg-primary-suave text-rodape font-semibold text-primary">{i + 1}</span>
                                <a href={href(`supervisao/folhas/${item.id_lote}`, { grupo: 'todas' })} className="tab font-semibold text-primary hover:underline">
                                  {item.folha_revisao}
                                </a>
                                <span className="text-nota text-muted-foreground">
                                  {/* Na trilha de CQ o tema já está no título dela. */}
                                {item.trilha === 'producao' ? `${item.tema} · ${item.etapa}` : item.etapa}
                                </span>
                                <span className={cn('text-nota', !item.a_atribuir && 'font-semibold text-alerta')}>
                                  {item.a_atribuir ? `${num(item.a_atribuir)} a atribuir` : 'nada a atribuir: vai ser pulada'}
                                </span>
                                <span className="ml-auto flex gap-0.5">
                                  <Button variant="ghost" size="icon-sm" disabled={ocupado || i === 0} onClick={() => mover(trilha, i, -1)} aria-label={`Subir ${item.folha_revisao}`}>
                                    <ArrowUp className="size-3.5" />
                                  </Button>
                                  <Button variant="ghost" size="icon-sm" disabled={ocupado || i === trilha.length - 1} onClick={() => mover(trilha, i, 1)} aria-label={`Descer ${item.folha_revisao}`}>
                                    <ArrowDown className="size-3.5" />
                                  </Button>
                                  <Button variant="ghost" size="icon-sm" disabled={ocupado} onClick={() => tirar(item)} aria-label={`Tirar ${item.folha_revisao} da fila`}>
                                    <X className="size-3.5" />
                                  </Button>
                                </span>
                              </li>
                            ))}
                          </ol>
                        </div>
                      ))}
                    </div>
                    <Select
                      className={cn('max-w-[440px] text-nota', fila.length > 0 && 'mt-2')}
                      value=""
                      disabled={ocupado || !candidatas.length}
                      onChange={(e) => {
                        const c = candidatas.find((k) => k.id_lote_etapa === Number(e.target.value))
                        if (c) adicionar(x, c)
                      }}
                      aria-label={`Pôr lote na fila de ${x.nome}`}
                    >
                      <option value="">{candidatas.length ? '+ Pôr um lote na fila…' : naFila.size ? 'Todos os lotes com cargas a atribuir já estão numa fila' : 'Nenhum lote com cargas a atribuir'}</option>
                      {candidatas.map((c) => (
                        <option key={c.id_lote_etapa} value={c.id_lote_etapa}>
                          {c.rotulo} · {num(c.a_atribuir)} a atribuir
                        </option>
                      ))}
                    </Select>
                  </td>
                </tr>
              )
            })}
          </tbody>
      </Tabela>

      {filas.recentes.length > 0 && (
        <Bloco className="gap-2">
          <TituloBloco titulo="Atribuídas pela fila nos últimos 7 dias" />
          <ul className="flex flex-col gap-1 text-nota">
            {filas.recentes.map((r) => (
              <li key={r.id}>
                <span className="text-muted-foreground">{dataHora(r.atribuida_em)} · </span>
                <b className="tab">{r.folha_revisao}</b> para <NomePessoa nome={r.nome} conta={r.responsavel} /> ({num(r.atribuidas)} cargas)
              </li>
            ))}
          </ul>
        </Bloco>
      )}
      <p className="text-nota text-muted-foreground">
        Na lista para pôr na fila entram os lotes com etapa aberta e cargas a atribuir que não estão na fila de ninguém; cada lote vai para a fila da atividade dele. Um lote da fila que não tem mais nada a atribuir (alguém pegou as cargas) é pulado e fica marcado aqui para você tirar. Desfazer uma conclusão não desfaz a atribuição.
      </p>
    </Conteudo>
  )
}
