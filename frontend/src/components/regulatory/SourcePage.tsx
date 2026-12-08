import { useState } from 'react'
import { apiRequest } from '../../api'
import { ErpButton } from '../erp'
import { casePath } from './regulatory'

type Props = { token: string; caseId: string; documentId: string; page: number }

export function OpenSourcePage({ token, caseId, documentId, page }: Props) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  async function openPage() {
    const viewer = window.open('about:blank', '_blank')
    if (!viewer) {
      setError('Permite abrir otra pestaña para consultar el PDF.')
      return
    }
    viewer.opener = null
    setError('')
    setPending(true)
    try {
      const path = casePath + '/' + caseId + '/documents/' + documentId + '/download?page=' + page
      const source = await apiRequest<{ url: string }>(token, path)
      const url = new URL(source.url, window.location.origin)
      if (!['http:', 'https:'].includes(url.protocol)) throw new Error('Enlace de respaldo inválido.')
      viewer.location.replace(url.href)
    } catch (err) {
      viewer.close()
      setError(err instanceof Error ? err.message : 'No se pudo abrir el PDF.')
    } finally {
      setPending(false)
    }
  }
  return <><ErpButton type="button" variant="ghost" disabled={pending}
    aria-label={'Abrir página ' + page + ' del PDF'} onClick={() => void openPage()}>Ver pág. {page}</ErpButton>
    {error && <small role="alert">{error}</small>}</>
}
