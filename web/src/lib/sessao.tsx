import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, type Atualizacao, type EstadoSincronizacao, type Eu, type Papel, type Status } from '@/lib/api'
import { useEvento, useEventos } from '@/lib/sse'

type Sessao = {
  status: Status | null
  eu: Eu | null
  conectado: boolean
  // Já se tentou carregar o usuário (com ou sem sucesso): antes disso o menu ainda não sabe o papel.
  pronta: boolean
  tem: (...papeis: Papel[]) => boolean
  // Último evento SSE recebido: as telas recarregam os dados quando chega um evento que lhes interessa.
  recarregar: () => void
}

const Ctx = createContext<Sessao | null>(null)

// Eventos que o plugin publica. Cada item da fase B acrescenta os seus aqui.
const EVENTOS = ['estado', 'carga', 'lote', 'fluxo', 'atividade', 'fila', 'qgis', 'sincronizacao', 'rede', 'cq', 'atualizacao', 'andamento', 'equipe']

export function SessaoProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status | null>(null)
  const [eu, setEu] = useState<Eu | null>(null)
  const [pronta, setPronta] = useState(false)
  const recarregar = useCallback(() => {
    api<Status>('/api/status').then(setStatus).catch(() => setStatus(null))
    // Sem banco ou sem credencial, fica sem usuário; não é erro da tela.
    api<Eu>('/api/eu')
      .then(setEu)
      .catch(() => setEu(null))
      .finally(() => setPronta(true))
  }, [])
  const { conectado } = useEventos(EVENTOS)
  useEvento(EVENTOS, (e) => {
    if (e.evento === 'estado') recarregar()
    // A sincronização em segundo plano (C3) avisa quando começa e quando termina: o indicador muda sem recarregar.
    if (e.evento === 'sincronizacao') {
      const sinc = e.dados as unknown as EstadoSincronizacao
      setStatus((s) => (s ? { ...s, sincronizacao: sinc, online: sinc.online ?? s.online } : s))
    }
    // Versão nova ou obrigatória (D-163): o aviso e o bloqueio aparecem sem recarregar.
    if (e.evento === 'atualizacao') {
      const atualizacao = e.dados as unknown as Atualizacao
      setStatus((s) => (s ? { ...s, atualizacao } : s))
      if (atualizacao.estado !== 'obrigatoria') recarregar()
    }
  })
  useEffect(() => recarregar(), [recarregar])
  const tem = useCallback((...p: Papel[]) => !!eu && p.some((x) => eu.papeis.includes(x)), [eu])
  return <Ctx.Provider value={{ status, eu, conectado, pronta, tem, recarregar }}>{children}</Ctx.Provider>
}

export function useSessao(): Sessao {
  const s = useContext(Ctx)
  if (!s) throw new Error('useSessao fora do SessaoProvider')
  return s
}

// Ciência de erros (D-66, D-212) ligada no Feixe? Desligada desde a rc.14 (D-218): o painel não fala dela.
export function useCienciaLigada(): boolean {
  return useSessao().status?.recursos?.ciencia ?? false
}

// Base offline (Levar trabalho) ligada no Feixe? Desligada no build até o piloto; liga numa máquina pela chave local.
export function useBaseOfflineLigada(): boolean {
  return useSessao().status?.recursos?.base_offline ?? false
}
