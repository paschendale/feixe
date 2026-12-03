import { useRef, useState } from 'react'
import { useEvento } from './sse'

// Andamento de uma ação demorada no plugin (decidir o CQ, abrir a próxima etapa, encerrar): quem espera manda um
// `pedido` no corpo e o servidor publica, pelo SSE, em que fase está e quantas folhas já foram.
export type Andamento = { fase: 'gravando' | 'cargas'; feitos: number; total: number; folha: string | null }

export function useAndamento() {
  const pedido = useRef<string | null>(null)
  const [andamento, setAndamento] = useState<Andamento | null>(null)
  useEvento(['andamento'], (e) => {
    if (pedido.current && e.dados.pedido === pedido.current) setAndamento(e.dados as unknown as Andamento)
  })
  return {
    andamento,
    // Novo pedido: zera o que se sabia e devolve o id para ir no corpo.
    comecar() {
      pedido.current = Math.random().toString(36).slice(2)
      setAndamento(null)
      return pedido.current
    },
    terminar() {
      pedido.current = null
      setAndamento(null)
    },
  }
}

// O que dizer enquanto espera: a fase e quantos de quantos. `nome` é "lote"/"lotes" ou "folha"/"folhas".
export function textoAndamento(a: Andamento | null, total: number, acao: string, [um, varios]: [string, string]) {
  const n = (k: number) => `${k} ${k === 1 ? um : varios}`
  if (a?.fase === 'cargas') return { titulo: `Gerando as cargas da etapa nova em ${n(a.total)}…`, feitos: undefined, total: undefined }
  if (a?.fase === 'gravando' && a.total > 1)
    return { titulo: `${acao}: ${a.feitos} de ${n(a.total)}${a.folha ? ` (última: ${a.folha})` : ''}…`, feitos: a.feitos, total: a.total }
  return { titulo: `${acao} ${total > 1 ? `em ${n(total)}` : ''}…`.replace(' …', '…'), feitos: undefined, total: undefined }
}
