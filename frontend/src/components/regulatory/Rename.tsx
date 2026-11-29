import { useRef, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Pencil } from 'lucide-react'

import { apiRequest, idempotencyKey } from '../../api'
import { ErpButton } from '../erp'
import { ErpModal } from '../erp/ErpModal'
import type { NameTarget } from './regulatory'

export type RenameItem = { target: NameTarget; current: string }
export type StartRename = (item: RenameItem) => void

export function RenameButton({ name, onClick }: { name: string; onClick: () => void }) {
  const label = 'Cambiar nombre de ' + name
  return <ErpButton variant="icon" className="regulatory-rename-button" title={label}
    aria-label={label} onClick={onClick} onKeyDown={event => { if (event.key === 'F2') { event.preventDefault(); onClick() } }}><Pencil size={16} aria-hidden="true" /></ErpButton>
}

export function RenameDialog({ item, token, onSaved, onClose }: {
  item: RenameItem; token: string; onSaved: (name: string) => void; onClose: () => void
}) {
  const [value, setValue] = useState(item.current)
  const lastRequest = useRef<{ name: string; key: string } | null>(null)
  const name = value.trim()
  const invalid = /[/\\]/.test(name) || Array.from(name).some(c => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127)
  const mutation = useMutation({
    mutationFn: async () => {
      if (lastRequest.current?.name !== name) {
        lastRequest.current = { name, key: idempotencyKey('regulatory-name') }
      }
      return apiRequest<{ name: string }>(token, '/regulatory/names', {
        method: 'PUT', headers: { 'Idempotency-Key': lastRequest.current.key },
        body: JSON.stringify({ ...item.target, name }),
      })
    },
    onSuccess: result => { onSaved(result.name); onClose() },
  })
  return <ErpModal title="Cambiar nombre" onClose={onClose} size="sm" initialFocusSelector="input" closeDisabled={mutation.isPending}>
    <form className="regulatory-rename-form" onSubmit={event => {
      event.preventDefault()
      if (name && !invalid && name !== item.current && !mutation.isPending) mutation.mutate()
    }}>
      <label>Nuevo nombre<input value={value} maxLength={160} required disabled={mutation.isPending}
        onFocus={event => event.currentTarget.select()} onChange={event => { setValue(event.target.value); mutation.reset() }} /></label>
      {invalid && <p role="alert">Usa un nombre sin barras ni caracteres de control.</p>}
      {mutation.error && <p className="form-error" role="alert">{mutation.error.message}</p>}
      <div className="regulatory-rename-actions">
        <ErpButton onClick={onClose} disabled={mutation.isPending}>Cancelar</ErpButton>
        <ErpButton type="submit" variant="primary" disabled={mutation.isPending || !name || invalid || name === item.current}>
          {mutation.isPending ? 'Guardando…' : 'Guardar'}</ErpButton>
      </div>
    </form>
  </ErpModal>
}
