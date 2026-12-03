import { Select } from '@/components/ui/select'
import type { ListaSubEquipes } from '@/lib/api'
import { useApi } from '@/lib/useApi'

// Entre quem a sugestão do diálogo de distribuir escolhe (D-198): '' = a sub-equipe de cada etapa (o padrão), '0' =
// toda a equipe, ou o id de uma sub-equipe, para todas as folhas. Só muda a sugestão: a lista continua com todos.
export function EscolhaSubEquipe({ valor, mudar, disabled }: { valor: string; mudar: (v: string) => void; disabled?: boolean }) {
  const { dados } = useApi<ListaSubEquipes>('/api/sub_equipes', ['equipe'])
  if (!dados?.itens.length) return null
  return (
    <label className="flex flex-wrap items-center gap-2 text-nota">
      <span className="font-medium">Sugerir entre</span>
      <Select className="h-8 w-72 max-w-full text-nota" value={valor} disabled={disabled} onChange={(e) => mudar(e.target.value)} aria-label="Sugerir entre">
        <option value="">A sub-equipe de cada etapa</option>
        <option value="0">Toda a equipe</option>
        <optgroup label="Sub-equipe">
          {dados.itens.map((s) => (
            <option key={s.id} value={s.id}>
              {s.nome} ({s.pessoas.filter((p) => !p.fora_da_equipe).length})
            </option>
          ))}
        </optgroup>
      </Select>
    </label>
  )
}

// O valor do seletor no corpo da sugestão: sem campo = a de cada etapa.
export const subEquipeDoCorpo = (v: string) => (v === '' ? undefined : Number(v))
