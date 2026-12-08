import { useQuery } from '@tanstack/react-query'
import { Download, RefreshCw } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { ApiError, apiRequest } from '../../api'
import { ErpButton, ErpDataTable, ErpEmptyState, ErpPageHeader, ErpPanel, ErpStatusBadge, ErpToolbar } from '../erp'
import './SystemErrorsPage.css'

type ErrorSource = 'API' | 'WORKER' | 'FRONTEND' | 'IMPORT'
type SystemError = {
  id: string
  source: ErrorSource
  level: 'ERROR' | 'WARNING'
  code: string
  message: string
  errorType: string
  correlationId: string | null
  occurredAt: string
  requestMethod: string | null
  route: string | null
  statusCode: number | null
  attempts: number | null
}
type ErrorPage = { items: SystemError[]; hasMore: boolean }
type ErrorExport = {
  schemaVersion: number
  generatedAt: string
  from: string
  to: string
  items: SystemError[]
  truncated: boolean
  limit: number
}
const sources: Record<ErrorSource, string> = { API: 'API', WORKER: 'Procesos de fondo', FRONTEND: 'Interfaz', IMPORT: 'Importaciones' }
const dateFormatter = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Guayaquil', year: 'numeric', month: '2-digit', day: '2-digit' })
const timeFormatter = new Intl.DateTimeFormat('es-EC', { timeZone: 'America/Guayaquil', dateStyle: 'medium', timeStyle: 'medium' })
const PAGE_SIZE = 50
const MAX_OFFSET = 10_000

export default function SystemErrorsPage({ tenantId, token, canRead }: { tenantId: string; token: string; canRead: boolean }) {
  const [since, setSince] = useState(() => dateFormatter.format(new Date(Date.now() - 6 * 86_400_000)))
  const [until, setUntil] = useState(() => dateFormatter.format(new Date()))
  const [source, setSource] = useState<ErrorSource | ''>('')
  const [offset, setOffset] = useState(0)
  const [downloading, setDownloading] = useState(false)
  const [downloadStatus, setDownloadStatus] = useState('')
  const [downloadError, setDownloadError] = useState('')
  const downloadController = useRef<AbortController | null>(null)
  useEffect(() => () => downloadController.current?.abort(), [])
  const validDates = Boolean(since && until && since <= until)
  const params = new URLSearchParams()
  if (since) params.set('since', `${since}T00:00:00-05:00`)
  if (until) params.set('until', `${until}T23:59:59.999-05:00`)
  if (source) params.set('source', source)
  const filterQuery = params.toString()
  const query = useQuery({
    queryKey: ['system-errors', tenantId, filterQuery, offset],
    queryFn: ({ signal }) => apiRequest<ErrorPage>(token, `/ops/errors?${filterQuery}&limit=${PAGE_SIZE}&offset=${offset}`, { signal }),
    enabled: canRead && validDates,
    retry: false,
  })
  const forbidden = !canRead || (query.error instanceof ApiError && query.error.status === 403)

  function changedFilter() {
    setOffset(0)
    setDownloadStatus('')
    setDownloadError('')
    downloadController.current?.abort()
  }

  async function download() {
    if (!canRead || !validDates || downloading) return
    const controller = new AbortController()
    downloadController.current = controller
    setDownloading(true)
    setDownloadError('')
    setDownloadStatus('')
    try {
      const result = await apiRequest<ErrorExport>(token, `/ops/errors/export?${filterQuery}`, { signal: controller.signal })
      if (controller.signal.aborted) return
      const blob = new Blob([JSON.stringify(result, null, 2)], { type: 'application/json;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = 'iaerp-errores.json'
      anchor.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1_000)
      setDownloadStatus(result.truncated
        ? `Se descargaron ${result.items.length} errores. El archivo alcanzó el límite de ${result.limit}; reduce el rango de fechas para consultar los demás.`
        : `Se descargaron ${result.items.length} errores en JSON.`)
    } catch {
      if (!controller.signal.aborted) setDownloadError('No se pudo descargar el archivo. Revisa tu acceso y vuelve a intentarlo.')
    } finally {
      if (downloadController.current === controller) {
        setDownloading(false)
        downloadController.current = null
      }
    }
  }

  return <>
    <ErpPageHeader eyebrow="Administración" title="Errores del sistema" subtitle="Historial de la empresa activa. Fechas y horas de Ecuador (UTC−5)." />
    {forbidden ? <ErpPanel title="Acceso al historial"><ErpEmptyState title="Sin permiso para consultar errores" description="Tu cuenta necesita el permiso de lectura de operaciones. Solicítalo al administrador de la empresa." /></ErpPanel> : <>
      <ErpToolbar ariaLabel="Filtros de errores">
        <label>Desde<input type="date" value={since} max={until || undefined} onChange={(event) => { setSince(event.target.value); changedFilter() }} /></label>
        <label>Hasta<input type="date" value={until} min={since || undefined} onChange={(event) => { setUntil(event.target.value); changedFilter() }} /></label>
        <label>Origen<select value={source} onChange={(event) => { setSource(event.target.value as ErrorSource | ''); changedFilter() }}>
          <option value="">Todos</option>
          {Object.entries(sources).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <ErpButton onClick={() => void query.refetch()} disabled={!validDates || query.isFetching}><RefreshCw size={16} aria-hidden="true" />Actualizar</ErpButton>
        <ErpButton variant="primary" onClick={() => void download()} disabled={!validDates || downloading}><Download size={16} aria-hidden="true" />{downloading ? 'Descargando…' : 'Descargar JSON'}</ErpButton>
      </ErpToolbar>
      {!validDates ? <p role="alert" className="form-error">Elige un rango de fechas válido: Desde no puede ser posterior a Hasta.</p> : null}
      {downloadError ? <p role="alert" className="form-error">{downloadError}</p> : null}
      {downloadStatus ? <p role="status">{downloadStatus}</p> : null}
      <ErpPanel title="Historial de errores" count={query.data?.items.length}>
        <p>Se muestran causas y referencias técnicas sin credenciales ni contenido de documentos. Cada descarga incluye hasta 5.000 registros del filtro elegido.</p>
        {!validDates ? null : query.isPending ? <p role="status">Cargando errores…</p> : query.isError ? <ErpEmptyState title="No se pudo consultar el historial" description="Vuelve a intentarlo. Si el problema continúa, contacta con soporte." action={<ErpButton onClick={() => void query.refetch()}>Reintentar</ErpButton>} /> : <>
          <ErpDataTable<SystemError> ariaLabel="Errores del sistema" rows={query.data.items} rowKey={(row) => row.id} emptyState={<ErpEmptyState title="Sin errores en este rango" description="No hay registros para los filtros elegidos. Puedes ampliar las fechas o elegir otro origen." />} columns={[
            { header: 'Fecha y hora', mobileLabel: 'Fecha y hora', cell: (row) => <time dateTime={row.occurredAt}>{timeFormatter.format(new Date(row.occurredAt))}</time> },
            { header: 'Origen', mobileLabel: 'Origen', cell: (row) => sources[row.source] },
            { header: 'Nivel', mobileLabel: 'Nivel', cell: (row) => <ErpStatusBadge tone={row.level === 'ERROR' ? 'danger' : 'warning'}>{row.level === 'ERROR' ? 'Error' : 'Aviso'}</ErpStatusBadge> },
            { header: 'Causa', mobileLabel: 'Causa', cell: (row) => <><strong>{row.message}</strong><small className="system-error-code">{row.code} · {row.errorType}</small></> },
            { header: 'Detalle técnico', mobileLabel: 'Detalle técnico', cell: (row) => <div className="system-error-detail">{row.route ? <code>{row.requestMethod} {row.route}</code> : null}{row.statusCode ? <span>HTTP {row.statusCode}</span> : null}{row.attempts !== null ? <span>Intentos: {row.attempts}</span> : null}<span>Correlación: <code>{row.correlationId ?? 'No disponible'}</code></span></div> },
          ]} />
          <div className="system-errors-pagination" aria-label="Paginación de errores">
            <ErpButton disabled={offset === 0 || query.isFetching} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Anterior</ErpButton>
            <span role="status">Página {Math.floor(offset / PAGE_SIZE) + 1} · {query.data.items.length} registros</span>
            <ErpButton disabled={!query.data.hasMore || query.isFetching || offset + PAGE_SIZE > MAX_OFFSET} onClick={() => setOffset(offset + PAGE_SIZE)}>Siguiente</ErpButton>
          </div>
          {query.data.hasMore && offset + PAGE_SIZE > MAX_OFFSET ? <p role="status">Se alcanzó el límite de consulta. Reduce el rango de fechas o elige un origen para revisar los demás errores.</p> : null}
        </>}
      </ErpPanel>
    </>}
  </>
}
