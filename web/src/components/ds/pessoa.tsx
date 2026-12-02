import { nomeCompleto, nomeCurto } from '@/lib/formato'

// Nome de pessoa: primeiro e último na tela, nome inteiro e conta no hover.
export function NomePessoa({ nome, conta, className }: { nome: string | null | undefined; conta?: string | null; className?: string }) {
  return (
    <span className={className} title={nomeCompleto(nome, conta)}>
      {nomeCurto(nome ?? conta)}
    </span>
  )
}
