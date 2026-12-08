import { useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'

import { apiRequest } from '../../api'
import { ErpButton, ErpDataTable, ErpPanel, ErpStatusBadge } from '../erp'
import { OpenSourcePage } from './SourcePage'
import { ambiguousFiling, availableDocuments, casePath, readingField, type CaseDetail, type DocumentEntry, type PdfReading } from './regulatory'

export function ReadingPanel({ token, tenantId, detail, document, name, canConfirm, onReview, onRead }: {
  token: string; tenantId: string; detail: CaseDetail; document: DocumentEntry; name: string
  onRead: (reading: PdfReading) => void
  canConfirm: boolean; onReview: (reading: PdfReading) => void
}) {
  const query = useQuery({
    queryKey: ['regulatory-reading', tenantId, detail.id, document.id],
    staleTime: 5 * 60_000,
    retry: false,
    queryFn: ({ signal }) => apiRequest<PdfReading>(token,
      casePath + '/' + detail.id + '/documents/' + document.id + '/reading', { signal }),
  })
  const reading = query.data
  useEffect(() => {
    if (reading?.documentId === document.id) onRead(reading)
  }, [reading, document.id, onRead])
  const usable = reading?.status === 'READABLE' || reading?.status === 'PARTIAL'
  const filing = detail.filings.find(f => f.declarationDocumentId === document.id || f.receiptDocumentId === document.id)
  const current = filing && !detail.filings.some(f => f.version > filing.version)
  const month = readingField(reading, 'period')
  const wrongMonth = reading?.periodMismatch || !!month && /^\d{4}-\d{2}$/.test(detail.periodLabel) && month !== detail.periodLabel
  const isNewDeclaration = availableDocuments(detail, 'DECLARATION').some(d => d.id === document.id)
  const hasReceipt = availableDocuments(detail, 'RECEIPT').some(d => d.sha256 !== document.sha256)
  const blockedReceipts = detail.documents.filter(d => d.role === 'RECEIPT' && d.confirmationBlocked)
  return <ErpPanel title="Ficha del PDF">
    <div className="regulatory-reading">
      <strong>{name}</strong>
      {query.isPending && <p role="status">Leyendo el PDF…</p>}
      {query.isError && <p role="status">{query.error.message} <ErpButton onClick={() => void query.refetch()}>Reintentar lectura</ErpButton></p>}
      {reading?.documentId === document.id && <>
        <div className="regulatory-reading-summary">
          {filing
            ? <ErpStatusBadge tone={current ? 'success' : 'neutral'}>Versión {filing.version} · {current ? 'Vigente' : 'Sustituida'}</ErpStatusBadge>
            : <ErpStatusBadge tone={usable ? 'warning' : 'neutral'}>{usable ? 'Pendiente de confirmación' : 'Revisión manual'}</ErpStatusBadge>}
          <span>{reading.pageCount} {reading.pageCount === 1 ? 'página' : 'páginas'}</span>
        </div>
        {filing && <p>Esta ficha muestra la lectura automática del PDF.{' '}
          <a href={'#regulatory-filing-' + filing.id}>Ver los valores confirmados de la versión {filing.version}</a>.</p>}
        {usable && reading.fields.length > 0 && <dl className="regulatory-reading-fields">{reading.fields.map(field =>
          <div key={field.key}><dt>{field.label}</dt><dd>{field.value} <small>pág. {field.page}</small></dd></div>)}</dl>}
        {usable && reading.amounts.length > 0 && <ErpDataTable rows={reading.amounts} rowKey={a => a.code}
          ariaLabel="Casilleros sugeridos por el PDF"
          columns={[{ header: 'Casillero', cell: a => a.code + ' · ' + a.label },
            { header: 'Importe USD', cell: a => a.amount }, { header: 'Página', cell: a => <OpenSourcePage token={token} caseId={detail.id} documentId={document.id} page={a.page} /> }]} />}
        {!!reading.warnings?.length && <ul>{reading.warnings.map(w => <li key={w}>{w}</li>)}</ul>}
        {ambiguousFiling(reading) && <p role="status">El PDF contiene fechas de presentación o períodos fiscales contradictorios. Para confirmar, adjunta un respaldo que identifique una única presentación.</p>}
        {wrongMonth && <p role="status">El PDF indica {month} y el expediente corresponde a {detail.periodLabel}. Revisa el período antes de registrar la presentación.</p>}
        {canConfirm && usable && isNewDeclaration && !wrongMonth && !ambiguousFiling(reading) && (hasReceipt
          ? <ErpButton variant="primary" onClick={() => onReview(reading)}>Revisar y confirmar</ErpButton>
          : <p>{blockedReceipts.length
            ? 'Revisa el período y la fecha de los acuses observados: ' + blockedReceipts.map(d => d.filename).join(', ') + '. Adjunta el acuse que corresponda a esta presentación.'
            : 'Adjunta el acuse de esta presentación para confirmar los valores.'}</p>)}
      </>}
    </div>
  </ErpPanel>
}
