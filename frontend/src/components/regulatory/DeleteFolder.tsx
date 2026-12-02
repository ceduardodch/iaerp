import { useId, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { apiRequest, idempotencyKey } from '../../api'
import { ErpButton } from '../erp'
import { ErpModal } from '../erp/ErpModal'

export type DeleteTarget = { kind: 'folder'; path: string[] } | { kind: 'case'; id: string }
export type DeleteItem = { target: DeleteTarget; name: string; pathLabel: string; count: number; parentPath: string[] }
export function DeleteFolderDialog({ item, token, onClose, onDeleted }: {
  item: DeleteItem; token: string; onClose: () => void; onDeleted: () => Promise<void>
}) {
  const [key] = useState(() => idempotencyKey('regulatory-folder-delete'))
  const [confirmed, setConfirmed] = useState(false)
  const descriptionId = useId()
  const mutation = useMutation({
    mutationFn: () => apiRequest<{ deletedCaseIds: string[]; deletedFolderNames: number }>(token, '/regulatory/folders', {
      method: 'DELETE', headers: { 'Idempotency-Key': key }, body: JSON.stringify(item.target),
    }),
    onSuccess: async () => { await onDeleted(); onClose() },
  })
  return <ErpModal title={item.target.kind === 'case' ? 'Borrar expediente vacío' : 'Borrar carpeta'} onClose={onClose} size="sm" describedById={descriptionId} initialFocusSelector="[data-cancel-delete]" closeDisabled={mutation.isPending}>
    <form className="regulatory-rename-form" onSubmit={event => { event.preventDefault(); if (confirmed && !mutation.isPending) mutation.mutate() }}>
      <div id={descriptionId}><strong>{item.name}</strong><p>{item.pathLabel}</p><p>{item.count === 1 ? 'Se eliminará 1 expediente vacío.' : `Se eliminarán ${item.count} expedientes vacíos.`} Las carpetas con documentos o presentaciones no se pueden borrar. Esta acción no elimina períodos ni evidencia tributaria.</p></div>
      <label className="regulatory-delete-confirm"><input type="checkbox" checked={confirmed} required disabled={mutation.isPending} onChange={event => setConfirmed(event.target.checked)} />Confirmo que quiero borrar esta carpeta o expediente vacío.</label>
      {mutation.error && <p className="form-error" role="alert">{mutation.error.message}</p>}
      <div className="regulatory-rename-actions"><ErpButton data-cancel-delete onClick={onClose} disabled={mutation.isPending}>Cancelar</ErpButton><ErpButton variant="danger" type="submit" disabled={!confirmed || mutation.isPending}>{mutation.isPending ? 'Borrando…' : 'Borrar'}</ErpButton></div>
    </form>
  </ErpModal>
}
