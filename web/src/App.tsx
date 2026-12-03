import { useEffect, useState } from 'react'
import { CloudOff, Download, Layers, RefreshCw } from 'lucide-react'
import { Logo } from '@/components/Logo'
import { RotuloEstavel, RotuloNegrito } from '@/components/ds'
import { AvisosProvider, useAvisar } from '@/lib/avisos'
import { hora, plural } from '@/lib/formato'
import { navegar, useRota } from '@/lib/rotas'
import { SessaoProvider, useSessao } from '@/lib/sessao'
import { useEvento } from '@/lib/sse'
import { enviar } from '@/lib/useApi'
import { cn } from '@/lib/utils'
import { telasDe } from '@/telas'

// Monta (ou remonta) o grupo Feixe no projeto aberto do QGIS (B1).
function BotaoCamadas() {
  const avisar = useAvisar()
  const { conectado, eu } = useSessao()
  const [ocupado, setOcupado] = useState(false)
  if (!eu?.papeis.length) return null
  async function montar() {
    setOcupado(true)
    try {
      const r = await enviar<{ modos: string[]; avisos?: string[] }>('/api/camadas/montar')
      const nomes: Record<string, string> = { execucao: 'Execução', cq: 'Controle de qualidade', supervisao: 'Supervisão' }
      avisar('Camadas no QGIS: ' + r.modos.map((m) => nomes[m] ?? m).join(', '))
      // Sem a CCAR, o grupo vem só com a Execução (C4): o porquê aparece também aqui.
      for (const a of r.avisos ?? []) avisar(a, 'erro')
    } catch (e) {
      avisar((e as Error).message, 'erro')
    } finally {
      setOcupado(false)
    }
  }
  return (
    <button
      onClick={montar}
      disabled={!conectado || ocupado}
      title="Monta o grupo Feixe no projeto aberto do QGIS"
      className="flex h-7 items-center gap-1.5 rounded-md bg-primary-suave px-2.5 font-medium text-primary hover:bg-primary/15 disabled:opacity-40"
    >
      <Layers className="size-3.5" /> <RotuloEstavel ocupado={ocupado} rotulo="Camadas no QGIS" rotuloOcupado="Montando…" />
    </button>
  )
}

// Primeiro e último nome: "Fulana de Tal" -> "FT".
function iniciais(nome: string) {
  const partes = nome.trim().split(/\s+/)
  return ((partes[0]?.[0] ?? '') + (partes.length > 1 ? partes[partes.length - 1][0] : '')).toUpperCase()
}

// Bolinha e texto da conexão: verde com o QGIS e a CCAR, laranja sem a CCAR, cinza com o QGIS fechado. Fora da
// produção, o ambiente vem junto (era um selo à parte).
function Conexao() {
  const { status, conectado } = useSessao()
  const online = conectado && !!status?.online
  const texto = !conectado ? 'QGIS fechado' : online ? 'Conectado' : 'Sem a CCAR'
  const ambiente = status?.rotulo_ambiente && !/produ/i.test(status.ambiente) ? status.rotulo_ambiente : null
  return (
    <span className="flex h-7 items-center gap-1.5 px-1" title={status?.detalhe || (conectado ? 'O painel está falando com o QGIS' : 'Reabra o Feixe pelo QGIS')}>
      <span className={cn('size-2 rounded-full', online ? 'bg-sucesso' : conectado ? 'bg-alerta' : 'bg-terciario')} />
      {texto}
      {ambiente ? ` · ${ambiente}` : ''}
    </span>
  )
}

// Sincronização do workspace com a CCAR (C3): sincronizado às hh:mm, sincronizando, offline com N pendentes. Clicar
// sincroniza agora (o mesmo "Sincronizar agora" da barra do QGIS).
function Sincronia() {
  const avisar = useAvisar()
  const { status, conectado } = useSessao()
  const s = status?.sincronizacao
  // O que o push recusou ou perdeu num conflito (e o relógio errado) também aparece aqui, não só no QGIS.
  useEvento(['sincronizacao', 'rede'], (e) => {
    if (e.evento === 'sincronizacao') for (const a of (e.dados.avisos as string[] | undefined) ?? []) avisar(a, 'erro')
    // A troca de online para offline e a volta (C4): o mesmo aviso da barra de mensagens do QGIS, uma vez só.
    if (e.evento === 'rede' && e.dados.texto) avisar(e.dados.texto as string, e.dados.online ? 'ok' : 'erro')
  })
  if (!conectado || !status?.credencial || !s) return null
  const pendentes = s.pendentes ?? 0
  const aEnviar = pendentes ? plural(pendentes, 'alteração a enviar', 'alterações a enviar') : null
  const hh = s.ultima_sincronizacao ? hora(s.ultima_sincronizacao) : null
  const offline = s.online === false || s.ultimo_estado === 'offline'
  let texto: string
  let Icone = RefreshCw
  if (s.em_andamento) texto = 'Sincronizando…'
  else if (offline) {
    texto = aEnviar ? `Offline · ${aEnviar}` : 'Offline'
    Icone = CloudOff
  } else if (s.ultimo_estado === 'erro') texto = 'Sincronização falhou'
  else if (aEnviar) texto = aEnviar
  else texto = hh ? `Sincronizado às ${hh}` : 'Ainda não sincronizado'
  const dica = [
    hh ? `Última sincronização às ${hh}.` : 'Ainda não sincronizou.',
    offline ? 'Sem a CCAR: o Feixe segue offline. O que você fizer em Minhas cargas fica guardado e vai para a CCAR quando a conexão voltar.' : null,
    s.ultimo_estado === 'erro' && s.mensagem ? `Última tentativa: ${s.mensagem}` : null,
    'Clique para sincronizar agora.',
  ]
    .filter(Boolean)
    .join(' ')
  async function agora() {
    try {
      await enviar('/api/sincronizar')
    } catch (e) {
      avisar((e as Error).message, 'erro')
    }
  }
  return (
    <button onClick={agora} disabled={s.em_andamento} title={dica} aria-live="polite" className="flex h-7 items-center gap-1.5 rounded-md px-2 hover:bg-preenchimento-2 hover:text-foreground disabled:opacity-80">
      <Icone className={cn('size-3.5', s.em_andamento && 'animate-spin')} aria-hidden />
      {texto}
    </button>
  )
}

// Atualização (D-163, D-178): o mesmo botão Atualizar da barra do QGIS. O Feixe se recarrega no QGIS sem reiniciar e
// abre o painel de novo (o servidor local muda de endereço).
function BotaoAtualizar({ versao }: { versao: string | null }) {
  const avisar = useAvisar()
  const [pedido, setPedido] = useState(false)
  async function atualizar() {
    setPedido(true)
    try {
      await enviar('/api/atualizar')
      avisar('Atualizando o Feixe no QGIS. O painel abre de novo em alguns segundos.')
    } catch (e) {
      avisar((e as Error).message, 'erro')
      setPedido(false)
    }
  }
  return (
    <button
      onClick={atualizar}
      disabled={pedido}
      className="inline-flex h-7 items-center gap-1.5 rounded-md bg-primary px-2.5 font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
    >
      <Download className="size-3.5" aria-hidden /> {pedido ? 'Atualizando no QGIS…' : `Atualizar${versao ? ` para a ${versao}` : ''}`}
    </button>
  )
}

function AvisoAtualizacao() {
  const { status, conectado } = useSessao()
  const a = status?.atualizacao
  if (!conectado || a?.estado !== 'disponivel') return null
  return (
    <div role="status" className="flex flex-wrap items-center justify-center gap-3 border-b border-border/70 bg-primary-suave px-6 py-2 text-nota text-primary">
      <span>
        Há uma versão nova do Feixe ({a.mais_recente}). Você está na {a.atual}.{a.notas ? ` ${a.notas}` : ''}
      </span>
      <BotaoAtualizar versao={a.mais_recente} />
    </div>
  )
}

// Versão obrigatória (D-163): o painel inteiro dá lugar ao aviso. Nada se perde: o que não foi enviado fica no
// QGIS e vai pela versão nova.
function Bloqueio() {
  const { status } = useSessao()
  const a = status?.atualizacao
  return (
    <main className="mx-auto flex max-w-xl flex-1 flex-col items-center justify-center gap-4 px-6 py-16 text-center">
      <h1 className="text-titulo-2 font-semibold">Atualize o Feixe para continuar</h1>
      <p className="text-texto-2 text-muted-foreground">
        Esta versão ({a?.atual}) não pode mais ser usada. A versão {a?.mais_recente} traz correções necessárias para
        trabalhar. O que você fez e ainda não foi enviado fica guardado e vai pela versão nova.
      </p>
      {a?.notas && <p className="text-nota text-muted-foreground">{a.notas}</p>}
      <BotaoAtualizar versao={a?.mais_recente ?? null} />
      <p className="text-nota text-muted-foreground">
        Se não der certo, no QGIS abra Complementos › Gerenciar e instalar complementos, procure o Feixe e clique em
        Atualizar complemento.
      </p>
    </main>
  )
}

function Casca() {
  const { eu, conectado, pronta, status } = useSessao()
  const bloqueado = status?.atualizacao?.estado === 'obrigatoria'
  const rota = useRota()
  const telas = telasDe(eu?.papeis ?? [])
  const atual = telas.find((t) => t.id === rota.tela)

  // Sem módulo no endereço (ou um que o papel não vê): vai para o Início.
  useEffect(() => {
    if (pronta && !atual && telas.length) navegar(telas[0].id)
  }, [pronta, atual, telas])

  const Componente = atual?.componente
  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-40 flex min-h-[52px] shrink-0 flex-wrap items-center gap-x-6 gap-y-2 border-b border-border/70 bg-card/80 px-6 py-2 backdrop-blur-xl backdrop-saturate-150">
        <a href="#/inicio" className="flex items-center gap-2 text-titulo-3 font-bold tracking-[-.01em] text-ibge">
          <Logo tamanho={22} /> feixe
        </a>
        <nav aria-label="Módulos" className="flex flex-wrap gap-0.5">
          {telas
            .filter((t) => !t.oculta)
            .map((t) => (
              <a
                key={t.id}
                href={`#/${t.id}`}
                aria-current={t.id === atual?.id ? 'page' : undefined}
                className={cn(
                  'rounded-md px-3 py-1.5 text-texto-2 transition-colors hover:bg-preenchimento-2 hover:text-foreground',
                  t.id === atual?.id && 'bg-preenchimento text-foreground',
                )}
              >
                <RotuloNegrito ativo={t.id === atual?.id} peso="font-medium">{t.rotulo}</RotuloNegrito>
              </a>
            ))}
        </nav>
        <div className="ml-auto flex flex-wrap items-center gap-2 text-nota text-muted-foreground">
          <Conexao />
          <Sincronia />
          <BotaoCamadas />
          <a
            href="#/sobre"
            className="ml-1 grid size-8 place-items-center rounded-full bg-primary text-rodape font-semibold text-primary-foreground hover:bg-primary/90"
            title={eu ? `${eu.nome} (${eu.conta}) · ${eu.papel_rotulo}${eu.uf ? ` · ${eu.uf}` : ''}: conta e sobre` : 'Conta e sobre'}
            aria-label={eu ? `${eu.nome}: conta e sobre` : 'Conta e sobre'}
          >
            {eu ? iniciais(eu.nome) : '?'}
          </a>
        </div>
      </header>
      {!conectado && (
        <div role="alert" className="border-b border-destructive/20 bg-perigo-suave px-6 py-2.5 text-center text-nota text-perigo">
          O QGIS fechou ou o plugin foi descarregado. Reabra o Feixe pelo QGIS.
        </div>
      )}
      <AvisoAtualizacao />
      {bloqueado ? <Bloqueio /> : Componente && <Componente />}
    </div>
  )
}

export default function App() {
  return (
    <SessaoProvider>
      <AvisosProvider>
        <Casca />
      </AvisosProvider>
    </SessaoProvider>
  )
}
