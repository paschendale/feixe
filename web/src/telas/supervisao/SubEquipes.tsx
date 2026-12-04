import { useState } from 'react'
import { Plus } from 'lucide-react'
import { Bloco, Carregando, RotuloEstavel, Tabela } from '@/components/ds'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import type { EtapaSubEquipe, ListaSubEquipes, Pessoa, SubEquipe } from '@/lib/api'
import { useAvisar } from '@/lib/avisos'
import { nomeCompleto, nomeCurto, num, plural } from '@/lib/formato'
import { enviar, useApi } from '@/lib/useApi'
import { cn } from '@/lib/utils'
import { Distribuir } from '../folhas/Distribuir'

// Etapas de um fluxo numa linha: "Aquisição · Revisão".
function porFluxo(etapas: EtapaSubEquipe[]) {
  const m = new Map<string, EtapaSubEquipe[]>()
  for (const e of etapas) m.set(e.fluxo, [...(m.get(e.fluxo) ?? []), e])
  return [...m.entries()]
}

// Supervisão › Equipe › Sub-equipes (D-194): quem faz cada etapa dos fluxos. A sugestão de quem recebe sai da
// sub-equipe da etapa primeiro; as outras pessoas da unidade continuam na escolha. Uma sub-equipe por etapa.
export default function SubEquipes({ equipe }: { equipe: Pessoa[] }) {
  const { dados, erro } = useApi<ListaSubEquipes>('/api/sub_equipes', ['equipe', 'fluxo'])
  const [editando, setEditando] = useState<SubEquipe | 'nova' | null>(null)
  // Depois de tirar alguém (D-204): os lotes dessas etapas que estão com quem saiu, para redistribuir na sub-equipe.
  const [redistribuir, setRedistribuir] = useState<{ lotes: number[]; sub: number } | null>(null)
  if (!dados) return <Carregando erro={erro} />
  const etapas = [...dados.itens.flatMap((s) => s.etapas), ...dados.sem_sub_equipe]
  const cobertas = dados.itens.reduce((n, s) => n + s.etapas.filter((e) => e.ativo).length, 0)

  return (
    <>
      <div className="flex flex-wrap items-start gap-4">
        <p className="min-h-12 max-w-[880px] flex-1 text-lede text-texto-2 [&_b]:font-semibold [&_b]:text-foreground">
          Sub-equipes dizem <b>quem trabalha em cada etapa</b>. Ao distribuir uma folha, o Feixe sugere primeiro quem é da sub-equipe da etapa; as outras pessoas da unidade continuam na lista, depois.{' '}
          {dados.itens.length > 0 ? (
            <>
              <b>{plural(dados.itens.length, 'sub-equipe cobre', 'sub-equipes cobrem')}</b> {plural(cobertas, 'etapa', 'etapas')}
              {dados.sem_sub_equipe.length > 0 && <>; nas outras {num(dados.sem_sub_equipe.length)}, a sugestão sai de toda a equipe</>}.
            </>
          ) : (
            'Sem sub-equipe, a sugestão sai de toda a equipe.'
          )}
        </p>
        <Button onClick={() => setEditando('nova')}>
          <Plus /> Nova sub-equipe
        </Button>
      </div>

      {dados.itens.length > 0 && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(340px,1fr))] gap-4">
          {dados.itens.map((s) => (
            <Bloco key={s.id}>
              <div className="flex items-baseline gap-2.5">
                <h2 className="text-corpo font-semibold">{s.nome}</h2>
                <span className="text-nota text-muted-foreground">
                  {plural(s.pessoas.filter((p) => !p.fora_da_equipe).length, 'pessoa', 'pessoas')} · {plural(s.etapas.length, 'etapa', 'etapas')}
                </span>
                <span className="flex-1" />
                <Button size="sm" variant="ghost" onClick={() => setEditando(s)}>
                  Editar
                </Button>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {s.pessoas.length === 0 && <span className="text-nota text-muted-foreground">ninguém ainda</span>}
                {s.pessoas.map((p) => (
                  <span
                    key={p.conta}
                    title={p.fora_da_equipe ? `${nomeCompleto(p.nome, p.conta)}: fora da equipe, não entra nas sugestões` : nomeCompleto(p.nome, p.conta)}
                    className={cn('rounded-full px-2.5 py-0.5 text-nota', p.fora_da_equipe ? 'bg-preenchimento-2 text-muted-foreground line-through' : 'bg-preenchimento-2')}
                  >
                    {nomeCurto(p.nome)}
                  </span>
                ))}
              </div>
              <ul className="flex flex-col gap-1 text-nota">
                {s.etapas.length === 0 && <li className="text-muted-foreground">Nenhuma etapa: ligue a sub-equipe a etapas pelo Editar ou no editor do fluxo.</li>}
                {porFluxo(s.etapas).map(([fluxo, es]) => (
                  <li key={fluxo} className="flex gap-2">
                    <span className="min-w-[140px] text-muted-foreground">{fluxo}</span>
                    <span className="font-medium">{es.map((e) => e.nome).join(' · ')}</span>
                  </li>
                ))}
              </ul>
            </Bloco>
          ))}
        </div>
      )}

      {dados.sem_sub_equipe.length > 0 && (
        <Bloco>
          <div className="flex flex-wrap items-baseline gap-2.5">
            <h2 className="text-corpo font-semibold">Etapas sem sub-equipe</h2>
            <span className="text-nota text-muted-foreground">a sugestão sai de toda a equipe</span>
          </div>
          <Tabela compacta>
            <thead>
              <tr>
                <th>Fluxo</th>
                <th>Etapa</th>
                <th className="text-right">Lotes nela agora</th>
              </tr>
            </thead>
            <tbody>
              {dados.sem_sub_equipe.map((e) => (
                <tr key={e.id}>
                  <td className="text-texto-2">{e.fluxo}</td>
                  <td className="font-medium">{e.nome}</td>
                  <td className="tab text-right">{num(e.abertas)}</td>
                </tr>
              ))}
            </tbody>
          </Tabela>
        </Bloco>
      )}

      <EditarSubEquipe sub={editando} equipe={equipe} etapas={etapas} subs={dados.itens} fechar={() => setEditando(null)} redistribuir={(lotes, sub) => setRedistribuir({ lotes, sub })} />
      {redistribuir && <Distribuir lotes={redistribuir.lotes} subInicial={String(redistribuir.sub)} fechar={() => setRedistribuir(null)} />}
    </>
  )
}

function EditarSubEquipe({ sub, equipe, etapas, subs, fechar, redistribuir }: { sub: SubEquipe | 'nova' | null; equipe: Pessoa[]; etapas: EtapaSubEquipe[]; subs: SubEquipe[]; fechar: () => void; redistribuir: (lotes: number[], sub: number) => void }) {
  const avisar = useAvisar()
  const [chave, setChave] = useState<string | null>(null)
  const [nome, setNome] = useState('')
  const [pessoas, setPessoas] = useState<Set<string>>(new Set())
  const [marcadas, setMarcadas] = useState<Set<number>>(new Set())
  const [ocupado, setOcupado] = useState(false)
  const atual = sub === 'nova' ? null : sub
  // Ao abrir (ou trocar de sub-equipe), o formulário parte do que está gravado.
  const k = sub === null ? null : atual ? `s${atual.id}` : 'nova'
  if (k !== chave) {
    setChave(k)
    setNome(atual?.nome ?? '')
    setPessoas(new Set(atual?.pessoas.filter((p) => !p.fora_da_equipe).map((p) => p.conta) ?? []))
    setMarcadas(new Set(atual?.etapas.map((e) => e.id) ?? []))
  }
  const nomeDe = new Map(subs.map((s) => [s.id, s.nome]))
  const fora = atual?.pessoas.filter((p) => p.fora_da_equipe) ?? []
  const ativas = etapas.filter((e) => e.ativo || marcadas.has(e.id))
  const movidas = ativas.filter((e) => marcadas.has(e.id) && e.id_sub_equipe && e.id_sub_equipe !== atual?.id)
  const alternar = <T,>(s: Set<T>, v: T) => {
    const n = new Set(s)
    if (n.has(v)) n.delete(v)
    else n.add(v)
    return n
  }

  async function salvar() {
    setOcupado(true)
    try {
      const corpo = { nome, pessoas: [...pessoas], etapas: [...marcadas] }
      const r = await enviar<{ id: number; lotes_de_quem_saiu: number[] }>(atual ? `/api/sub_equipes/${atual.id}` : '/api/sub_equipes', corpo, atual ? 'PUT' : 'POST')
      fechar()
      if (r.lotes_de_quem_saiu.length) {
        // Quem saiu ainda está com lotes destas etapas: abre o Distribuir com eles, a sugestão já nesta sub-equipe.
        avisar(`Sub-equipe ${nome.trim()} salva. Quem saiu está com ${plural(r.lotes_de_quem_saiu.length, 'lote', 'lotes')} destas etapas: confira a redistribuição.`)
        redistribuir(r.lotes_de_quem_saiu, r.id)
      } else avisar(atual ? `Sub-equipe ${nome.trim()} salva.` : `Sub-equipe ${nome.trim()} criada.`)
    } catch (e) {
      avisar((e as Error).message, 'erro')
    } finally {
      setOcupado(false)
    }
  }

  async function excluir() {
    if (!atual) return
    setOcupado(true)
    try {
      await enviar(`/api/sub_equipes/${atual.id}`, {}, 'DELETE')
      avisar(`Sub-equipe ${atual.nome} excluída: ${atual.etapas.length ? 'as etapas dela voltam a usar toda a equipe' : 'não tinha etapas'}.`)
      fechar()
    } catch (e) {
      avisar((e as Error).message, 'erro')
    } finally {
      setOcupado(false)
    }
  }

  return (
    <Dialog open={sub !== null} onOpenChange={(v) => !v && !ocupado && fechar()}>
      <DialogContent className="max-w-3xl" travado={ocupado}>
        <DialogHeader>
          <DialogTitle>{atual ? 'Editar sub-equipe' : 'Nova sub-equipe'}</DialogTitle>
          <DialogDescription>Quem trabalha nestas etapas. Ao distribuir um lote numa delas, a sugestão sai destas pessoas; as outras da unidade continuam na lista, depois.</DialogDescription>
        </DialogHeader>
        <label className="flex max-w-sm flex-col gap-1 text-nota font-medium">
          Nome
          <Input value={nome} onChange={(e) => setNome(e.target.value)} placeholder="ex.: Hidrografia" />
        </label>
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-2 text-nota font-semibold">
            Pessoas <span className="font-normal text-muted-foreground">· {num(pessoas.size)} de {num(equipe.length)} da equipe</span>
          </legend>
          <div className="grid max-h-[28vh] grid-cols-[repeat(auto-fill,minmax(220px,1fr))] gap-1.5 overflow-auto">
            {equipe.map((p) => {
              const on = pessoas.has(p.conta)
              return (
                <label key={p.conta} title={nomeCompleto(p.nome, p.conta)} className={cn('flex min-w-0 cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5', on ? 'bg-info-suave' : 'bg-preenchimento-2')}>
                  <input type="checkbox" checked={on} onChange={() => setPessoas((s) => alternar(s, p.conta))} />
                  <span className="truncate">{nomeCurto(p.nome)}</span>
                </label>
              )
            })}
          </div>
          {fora.length > 0 && (
            <span className="text-rodape text-muted-foreground">
              {fora.map((p) => nomeCurto(p.nome)).join(', ')} {fora.length === 1 ? 'está' : 'estão'} fora da equipe: {fora.length === 1 ? 'continua' : 'continuam'} aqui, sem entrar nas sugestões, e {fora.length === 1 ? 'volta' : 'voltam'} junto se for trazido de volta.
            </span>
          )}
        </fieldset>
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-2 text-nota font-semibold">
            Etapas <span className="font-normal text-muted-foreground">· {num(marcadas.size)} marcadas</span>
          </legend>
          <div className="flex max-h-[30vh] flex-col gap-2 overflow-auto">
            {porFluxo(ativas).map(([fluxo, es]) => (
              <div key={fluxo} className="flex items-start gap-3 rounded-lg border border-border px-3 py-2">
                <span className="w-44 shrink-0 text-nota font-medium leading-7">{fluxo}</span>
                <div className="flex flex-wrap gap-1.5">
                  {es.map((e) => {
                    const on = marcadas.has(e.id)
                    const outra = e.id_sub_equipe && e.id_sub_equipe !== atual?.id ? nomeDe.get(e.id_sub_equipe) : null
                    return (
                      <label key={e.id} title={outra ? `Hoje com a sub-equipe ${outra}` : undefined} className={cn('flex h-7 cursor-pointer items-center gap-1.5 rounded-full px-2.5 text-nota', on ? 'bg-info-suave font-medium text-primary' : 'bg-preenchimento-2')}>
                        <input type="checkbox" checked={on} onChange={() => setMarcadas((s) => alternar(s, e.id))} />
                        {e.nome}
                        {outra && <span className="text-rodape font-semibold text-alerta">· {outra}</span>}
                      </label>
                    )
                  })}
                </div>
              </div>
            ))}
          </div>
          <span className={cn('text-rodape', movidas.length ? 'text-alerta' : 'text-muted-foreground')}>
            {movidas.length
              ? `Uma sub-equipe por etapa: ${movidas.map((e) => `${e.fluxo} › ${e.nome}`).join(', ')} ${movidas.length === 1 ? 'sai' : 'saem'} de ${[...new Set(movidas.map((e) => nomeDe.get(e.id_sub_equipe!)))].join(', ')} e ${movidas.length === 1 ? 'passa' : 'passam'} para esta.`
              : 'Uma sub-equipe por etapa; a etapa de outra aparece com o nome dela. Também dá para escolher no editor do fluxo.'}
          </span>
        </fieldset>
        <DialogFooter className="items-center gap-2 sm:justify-between">
          {atual ? (
            <Button variant="ghost" className="text-perigo" disabled={ocupado} onClick={excluir}>
              Excluir sub-equipe
            </Button>
          ) : (
            <span />
          )}
          <div className="flex gap-2">
            <Button variant="outline" disabled={ocupado} onClick={fechar}>
              Cancelar
            </Button>
            <Button disabled={!nome.trim() || ocupado} onClick={salvar}>
              <RotuloEstavel ocupado={ocupado} rotulo="Salvar" rotuloOcupado="Salvando…" />
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
