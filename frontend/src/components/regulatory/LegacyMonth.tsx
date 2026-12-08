import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'

import { idempotencyKey } from '../../api'
import { ErpButton } from '../erp'
import { casePath, save, type CaseDetail } from './regulatory'

const monthNames = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']

export function LegacyMonth({ token, detail, onSaved }: { token: string; detail: CaseDetail; onSaved: () => Promise<void> }) {
  const [month, setMonth] = useState('')
  const [choose, setChoose] = useState(false)
  const [reason, setReason] = useState('')
  const latest = detail.filings[0]
  const mutation = useMutation({
    mutationFn: () => save(token, casePath + '/' + detail.id + '/fiscal-period', idempotencyKey('regulatory-link'), {
      fiscalMonth: Number(month),
      ...(choose && latest ? { selectedFilingId: latest.id, selectionReason: reason.trim() } : {}),
    }),
    onSuccess: onSaved,
  })
  return <form className="regulatory-fields" onSubmit={event => { event.preventDefault(); mutation.mutate() }}>
    <label>Mes fiscal de la presentación confirmada
      <select required value={month} onChange={event => setMonth(event.target.value)} disabled={mutation.isPending}>
        <option value="">Seleccionar mes de {detail.year}</option>
        {monthNames.map((name, index) => <option key={name} value={index + 1}>{name} {detail.year}</option>)}
      </select>
    </label>
    {latest && <label>
      <input type="checkbox" checked={choose} onChange={event => setChoose(event.target.checked)} />
      Hay varias presentaciones de la misma fecha. Confirmo como vigente {latest.reference} ({latest.filedOn}).
    </label>}
    {choose && <label>Acuse o respaldo que justifica la elección
      <textarea required maxLength={500} value={reason} onChange={event => setReason(event.target.value)} />
    </label>}
    <ErpButton type="submit" disabled={!month || mutation.isPending || (choose && !reason.trim())}>Vincular mes a Tributario</ErpButton>
    {mutation.error && <p role="alert">{mutation.error.message}</p>}
  </form>
}
