import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'

import {
  apiRequest,
  idempotencyKey,
  type DashboardTax,
  type TaxBulkResult,
  type TaxEvidence,
  type AnalyticClassification,
  type TaxDocumentDossier,
  type TaxAnnex,
  type TaxFiscalDocument,
  type TaxIvaSummary,
  type TaxOwnDocumentsResult,
  type TaxPeriod,
  type TaxXmlRecoveryJob,
} from '../../api'
import { ErpButton, ErpDataTable, ErpEmptyState, ErpMetricGrid, ErpPageHeader, ErpPanel, ErpStatusBadge, ErpTabs, ErpToolbar } from '../erp'
import { AnnualYearSelect } from '../erp/AnnualList'
import { fiscalYear, fiscalCents, formatCents } from '../../utils/annualDocuments'
import { AnnualFiledTable } from './AnnualFiledTable'
import './TaxPage.css'

function groupPurchasesBySupplier(documents: TaxFiscalDocument[]) {
  type Supplier = { key: string; name: string; identification: string; cents: bigint; preliminary: number; items: TaxFiscalDocument[] }
  const suppliers = new Map<string, Supplier>()
  for (const document of documents) {
    const identification = document.counterpartyIdentification?.trim() ?? ''
    const name = document.counterpartyName?.trim() || identification || 'Sin proveedor identificado'
    const key = identification ? `id:${identification}` : `name:${name.toLocaleUpperCase('es')}`
    const supplier = suppliers.get(key) ?? { key, name, identification, cents: 0n, preliminary: 0, items: [] }
    if (!document.cancelledAt) {
      const cents = fiscalCents(document.total)
      supplier.cents += document.docType === 'NOTA_CREDITO' && cents > 0n ? -cents : cents
      if (document.isPreliminary) supplier.preliminary++
    }
    supplier.items.push(document)
    suppliers.set(key, supplier)
  }
  return [...suppliers.values()].sort((a, b) =>
    a.cents === b.cents ? a.name.localeCompare(b.name, 'es') || a.key.localeCompare(b.key) : (a.cents > b.cents ? -1 : 1),
  )
}

const MONTHS = [
  'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
  'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre',
]

const STATUS_LABELS: Record<string, string> = {
  PENDIENTE_DESCARGA: 'Pendiente de bajar del SRI',
  EVIDENCIA_INCOMPLETA: 'Evidencia incompleta',
  LISTO_REVISAR: 'Listo para revisar',
  LISTO_DECLARAR: 'Listo para declarar',
  DECLARADO: 'Declarado',
}

const RECOVERY_REASONS: Record<string, string> = {
  SRI_REDIRECT: 'El servicio del SRI redirigió la consulta.',
  SRI_RESPONSE_INVALID: 'El SRI respondió sin una autorización válida para leer.',
  SRI_TIMEOUT: 'El SRI tardó demasiado en responder.',
  HTTP_TIMEOUT: 'Se agotó el tiempo de espera de la consulta.',
  HTTP_ERROR: 'El servicio del SRI devolvió un error HTTP.',
  SRI_PENDING: 'El comprobante sigue pendiente de autorización en el SRI.',
  SRI_NOT_AUTHORIZED: 'El SRI informó que el comprobante no está autorizado.',
  SRI_XML_UNAVAILABLE: 'El SRI no entregó el XML autorizado.',
  CONNECTION_ERROR: 'No se pudo conectar con el servicio del SRI.',
}

const STATUS_TONES: Record<string, 'neutral' | 'success' | 'warning' | 'danger'> = {
  PENDIENTE_DESCARGA: 'neutral',
  EVIDENCIA_INCOMPLETA: 'warning',
  LISTO_REVISAR: 'warning',
  LISTO_DECLARAR: 'success',
  DECLARADO: 'success',
}

function monthName(month: number): string {
  return MONTHS[month - 1] ?? String(month)
}

function formatDashboardCurrency(value: string): string {
  const match = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(value)
  if (!match) return `$${value}`
  const sign = match[1] ?? ''
  const integer = match[2] ?? '0'
  const decimal = match[3] ?? ''
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, '.')
  return `${sign}$${grouped},${decimal.padEnd(2, '0')}`
}

const MOVEMENT_LABELS: Record<string, string> = {
  PAYMENT: 'Cobro',
  RETENTION: 'Retención aplicada',
  DISCOUNT: 'Descuento',
  CREDIT_NOTE: 'Nota de crédito',
  REVERSAL: 'Reverso',
}

const DOCUMENT_TYPE_LABELS: Record<string, string> = {
  FACTURA: 'Factura',
  RETENCION: 'Retención',
  NOTA_CREDITO: 'Nota de crédito',
  NOTA_DEBITO: 'Nota de débito',
  LIQUIDACION: 'Liquidación',
}

type TaxTab = 'month' | 'year' | 'retentions'

type HistoricalTaxCandidate = {
  id: string
  documentNumber: string
  accessKey: string
  issueDate: string
  customerName: string
  subtotal: string
  taxTotal: string
  total: string
  approved: boolean
  xmlOriginalMissing: boolean
}

/**
 * Historia del comprobante: qué retención le hicieron, qué cobros entraron (con
 * su referencia bancaria si vinieron del extracto) y cuánto falta.
 */
function DossierView({ dossier }: { dossier: TaxDocumentDossier }) {
  const issuedPurchase = dossier.isIssuedPurchase ?? (dossier.docType === 'LIQUIDACION' && dossier.direction === 'EMITIDO')
  return (
    <div className="tax-dossier">
      <ul className="tax-dossier-tree">
        <li className="tax-dossier-root">
          <strong>{dossier.docType}</strong> {dossier.accessKey ?? ''} · ${dossier.total}
        </li>

        {dossier.retentions.map((retention) => (
          <li key={retention.accessKey ?? retention.issueDate}>
            <span className="tax-dossier-label">Retención</span> {retention.issueDate}
            {retention.issuerName ? ` · ${retention.issuerName}` : ''}
            <br />
            {(!retention.isdLines?.length || Number(retention.ivaAmount) > 0 || Number(retention.incomeTaxAmount) > 0) && (
              <small>IVA ${retention.ivaAmount} · Renta ${retention.incomeTaxAmount}</small>
            )}
            {retention.isdLines?.map((line, index) => (
              <div key={index}>
                <small>ISD {line.sriCode} · Base ${line.baseAmount} · {Number(line.percentage)} % · Retenido ${line.retainedAmount}</small>
              </div>
            ))}
          </li>
        ))}

        {dossier.movements.map((movement, index) => (
          <li key={`${movement.movementType}-${index}`}>
            <span className="tax-dossier-label">
              {MOVEMENT_LABELS[movement.movementType] ?? movement.movementType}
            </span>{' '}
            ${movement.amount}
            {movement.bankReference ? (
              <>
                <br />
                <small>Banco · {movement.bankReference}</small>
              </>
            ) : movement.reference ? (
              <>
                <br />
                <small>Ref. {movement.reference}</small>
              </>
            ) : null}
          </li>
        ))}
      </ul>

      {!issuedPurchase && <dl className="tax-dossier-summary">
        <div>
          <dt>Retención IVA</dt><dd>${dossier.retainedIva}</dd>
        </div>
        <div>
          <dt>Retención renta</dt><dd>${dossier.retainedIncomeTax}</dd>
        </div>
        {dossier.retentions.some((retention) => retention.isdLines?.length) && (
          <div><dt>Retención de ISD</dt><dd>${dossier.retainedIsd}</dd></div>
        )}
        {dossier.docType !== 'RETENCION' ? (
          <div className="tax-dossier-net">
            <dt>Neto esperado</dt><dd>${dossier.expectedNet}</dd>
          </div>
        ) : null}
        {dossier.receivableId ? (
          <>
            <div><dt>Cobrado</dt><dd>${dossier.collectedAmount}</dd></div>
            <div><dt>Pendiente</dt><dd>${dossier.outstandingAmount}</dd></div>
          </>
        ) : null}
      </dl>}

      {dossier.notes.map((note) => (
        <p key={note} className="fine-print">{note}</p>
      ))}
    </div>
  )
}

/**
 * Sección tributaria (ADR 0012): evidencia del SRI por periodo y valores listos
 * para copiar al formulario. Nada se calcula en el cliente; todo viene del
 * servidor con la trazabilidad de los documentos que respaldan cada cifra.
 */
export function TaxPage({
  token,
  tenantId,
  canWrite,
  initialTab = 'year',
  restoreView = true,
}: {
  token: string
  tenantId: string
  canWrite: boolean
  initialTab?: TaxTab
  restoreView?: boolean
}) {
  const queryClient = useQueryClient()
  const [savedView] = useState(() => {
    if (!restoreView) return null
    const view = window.history.state?.taxView
    if (view?.tenantId !== tenantId) return null
    return {
      tab: view.tab === 'year' || view.tab === 'month' || view.tab === 'retentions' ? view.tab as TaxTab : initialTab,
      year: Number.isInteger(view.year) && view.year >= 2000 && view.year <= 2100 ? Number(view.year) : fiscalYear(),
      periodId: typeof view.periodId === 'string' ? view.periodId : null,
    }
  })
  const [tab, setTab] = useState<TaxTab>(savedView?.tab ?? initialTab)
  const [year, setYear] = useState(() => savedView?.year ?? fiscalYear())
  const uploadDisclosureRef = useRef<HTMLDetailsElement>(null)
  const periodPickerRef = useRef<HTMLDetailsElement>(null)
  const [selectedPeriodId, setSelectedPeriodId] = useState<string | null>(savedView?.periodId ?? null)
  const [copiedField, setCopiedField] = useState<string | null>(null)
  const [atsPaymentMethod, setAtsPaymentMethod] = useState('20')
  const [atsForeignChoices, setAtsForeignChoices] = useState<Record<string, string>>({})
  const [generatedAnnex, setGeneratedAnnex] = useState<TaxAnnex | null>(null)
  const [selectedFiles, setSelectedFiles] = useState<File[]>([])
  const [filingReceipt, setFilingReceipt] = useState<File | null>(null)
  const [applyRetentions, setApplyRetentions] = useState(false)
  const [openDossierId, setOpenDossierId] = useState<string | null>(null)
  const [exceptionEvidence, setExceptionEvidence] = useState<Record<string, string>>({})
  const [groupByClassificationId, setGroupByClassificationId] = useState('')
  const [incomeTaxScenario, setIncomeTaxScenario] = useState<'NONE' | '25' | 'CUSTOM'>('NONE')
  const [manualRate, setManualRate] = useState('')
  const [draftRate, setDraftRate] = useState('')
  const evidenceInputRef = useRef<HTMLInputElement>(null)

  const periodsQuery = useQuery({
    queryKey: ['tax', tenantId, 'periods'],
    queryFn: () => apiRequest<TaxPeriod[]>(token, '/tax/periods'),
  })

  const periods = useMemo(
    () => (periodsQuery.data ?? []).filter((period) => period.obligationType === 'IVA'),
    [periodsQuery.data],
  )
  const activePeriod = periods.find((period) => period.id === selectedPeriodId) ?? periods[0]
  const activePeriodId = activePeriod?.id ?? null

  useEffect(() => {
    const periodId = periodsQuery.isSuccess ? activePeriodId : selectedPeriodId
    window.history.replaceState({ ...window.history.state, taxView: { tenantId, tab, year, periodId } }, '')
  }, [tenantId, tab, year, activePeriodId, selectedPeriodId, periodsQuery.isSuccess])

  useEffect(() => () => {
    if (window.history.state?.taxView?.tenantId === tenantId) {
      const state = { ...window.history.state }
      delete state.taxView
      window.history.replaceState(state, '')
    }
  }, [tenantId])

  useEffect(() => {
    setAtsPaymentMethod('20')
    setAtsForeignChoices({})
    setGeneratedAnnex(null)
    setFilingReceipt(null)
  }, [activePeriodId, token])

  const dashboardAsOf = tab !== 'month' ? `${year}-12-31` : activePeriod
    ? `${activePeriod.year}-${String(activePeriod.month).padStart(2, '0')}-01`
    : undefined
  const dashboardParameters = new URLSearchParams()
  if (dashboardAsOf) dashboardParameters.set('as_of', dashboardAsOf)
  const appliedRate = incomeTaxScenario === '25' ? '25' : manualRate
  if (appliedRate) dashboardParameters.set('income_tax_rate', appliedRate)
  const dashboardQueryString = dashboardParameters.toString()
  const dashboardQuery = useQuery({
    queryKey: ['tax', tenantId, 'dashboard', dashboardAsOf, appliedRate],
    queryFn: () => apiRequest<DashboardTax>(
      token,
      `/tax/dashboard${dashboardQueryString ? `?${dashboardQueryString}` : ''}`,
    ),
  })

  const annual = dashboardQuery.data?.annual
  const ivaQuery = useQuery({
    queryKey: ['tax', tenantId, 'iva', activePeriodId],
    queryFn: () => apiRequest<TaxIvaSummary>(token, `/tax/periods/${activePeriodId}/iva`),
    enabled: Boolean(activePeriodId),
  })

  const documentsQuery = useQuery({
    queryKey: ['tax', tenantId, 'documents', activePeriodId],
    queryFn: () =>
      apiRequest<TaxFiscalDocument[]>(token, `/tax/periods/${activePeriodId}/documents`),
    enabled: Boolean(activePeriodId),
  })

  const atsCustomerTypesQuery = useQuery({
    queryKey: ['tax', tenantId, 'ats-customer-types', activePeriodId],
    queryFn: () => apiRequest<Record<string, string>>(token, '/tax/ats/customer-types'),
    enabled: Boolean(activePeriodId),
  })

  const foreignCustomers = useMemo(() => {
    const customers = new Map<string, string>()
    for (const document of documentsQuery.data ?? []) {
      if (document.direction !== 'EMITIDO' || document.isIssuedPurchase || ['RETENCION', 'LIQUIDACION'].includes(document.docType)) continue
      const id = (document.counterpartyIdentification ?? '').replace(/[ -]/g, '')
      if (!/^[A-Za-z0-9]{3,13}$/.test(id) || /^\d{10}$|^\d{13}$/.test(id)) continue
      customers.set(id, document.counterpartyName ?? id)
    }
    return [...customers.entries()]
  }, [documentsQuery.data])
  const foreignTypeFor = (id: string): string => {
    if (Object.hasOwn(atsForeignChoices, id)) return atsForeignChoices[id] ?? ''
    const saved = atsCustomerTypesQuery.data ?? {}
    return Object.hasOwn(saved, id) ? saved[id] ?? '' : ''
  }
  const foreignCustomerTypes = Object.fromEntries(foreignCustomers.flatMap(([id]) => {
    const type = foreignTypeFor(id)
    return type ? [[id, type]] : []
  }))

  const classificationsQuery = useQuery({
    queryKey: ['analytic-classifications'],
    queryFn: () => apiRequest<AnalyticClassification[]>(token, '/analytic-classifications'),
  })

  const historicalCandidatesQuery = useQuery({
    queryKey: ['tax', tenantId, 'historical-tax-candidates', activePeriodId],
    queryFn: () => apiRequest<HistoricalTaxCandidate[]>(
      token,
      `/tax/periods/${activePeriodId}/historical-tax-candidates`,
    ),
    enabled: Boolean(activePeriodId),
  })

  const xmlRecoveryQuery = useQuery({
    queryKey: ['tax', tenantId, 'xml-recovery', activePeriodId],
    queryFn: () => apiRequest<TaxXmlRecoveryJob | null>(
      token,
      `/tax/periods/${activePeriodId}/xml-recovery`,
    ),
    enabled: Boolean(activePeriodId),
    refetchInterval: (query) => {
      const job = query.state.data
      return job?.status === 'QUEUED' || job?.status === 'RUNNING' ? 3000 : false
    },
  })

  const recoveryReceiverMismatches = xmlRecoveryQuery.data?.items.filter(
    item => item.failureReason === 'RECEIVER_MISMATCH',
  ).length ?? 0
  const recoveryOtherFailures = (xmlRecoveryQuery.data?.failedCount ?? 0) - recoveryReceiverMismatches
  const blockedReceiverCount = xmlRecoveryQuery.data?.blockedReceiverCount ?? 0

  const recoveryMissingDocuments = useMemo(() => {
    const docsById = new Map((documentsQuery.data ?? []).map(document => [document.id, document]))
    return (xmlRecoveryQuery.data?.items ?? []).flatMap(item => {
      const document = docsById.get(item.documentId)
      if (!document || !document.isPreliminary || item.failureReason === 'RECEIVER_MISMATCH' ||
          (item.status !== 'UNAVAILABLE' && item.status !== 'FAILED')) return []
      return [{ document, reason: item.failureReason && RECOVERY_REASONS[item.failureReason] }]
    })
  }, [documentsQuery.data, xmlRecoveryQuery.data?.items])

  useEffect(() => {
    if (xmlRecoveryQuery.data?.status === 'COMPLETED') {
      void queryClient.invalidateQueries({
        predicate: (query) => query.queryKey[0] === 'tax' && query.queryKey[1] === tenantId && query.queryKey[2] !== 'xml-recovery',
      })
    }
  }, [queryClient, tenantId, xmlRecoveryQuery.data?.completedAt, xmlRecoveryQuery.data?.status])

  // Carga en bloque: primero se revisa (no escribe), luego se confirma.
  function bulkFormData(files: File[], apply: boolean): FormData {
    const body = new FormData()
    for (const file of files) body.append('files', file)
    body.append('apply', apply ? 'true' : 'false')
    if (apply && applyRetentions) body.append('applyRetentions', 'true')
    return body
  }

  const previewBulk = useMutation({
    mutationFn: (files: File[]) =>
      apiRequest<TaxBulkResult>(token, '/tax/evidence/bulk', {
        method: 'POST',
        body: bulkFormData(files, false),
      }),
  })

  const applyBulk = useMutation({
    mutationFn: (files: File[]) =>
      apiRequest<TaxBulkResult>(token, '/tax/evidence/bulk', {
        method: 'POST',
        headers: { 'Idempotency-Key': idempotencyKey('tax-bulk') },
        body: bulkFormData(files, true),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['tax'] })
    },
  })

  const bulkResult = applyBulk.data ?? previewBulk.data ?? null

  // Historia del comprobante: se pide solo cuando el usuario despliega la fila.
  const dossierQuery = useQuery({
    queryKey: ['tax', tenantId, 'dossier', openDossierId],
    queryFn: () =>
      apiRequest<TaxDocumentDossier>(token, `/tax/documents/${openDossierId}/dossier`),
    enabled: Boolean(openDossierId),
  })

  const generateAts = useMutation({
    mutationFn: (periodId: string) => apiRequest<TaxAnnex>(token, `/tax/periods/${periodId}/ats`, {
      method: 'POST',
      headers: { 'Idempotency-Key': idempotencyKey('tax-ats') },
      body: JSON.stringify({
        missingSalesPaymentMethod: atsPaymentMethod || null,
        ...(Object.keys(foreignCustomerTypes).length ? { foreignCustomerTypes } : {}),
      }),
    }),
    onSuccess: (annex) => {
      setGeneratedAnnex(annex)
      void queryClient.invalidateQueries({ queryKey: ['tax', tenantId, 'ats-customer-types'] })
    },
  })

  const approveHistoricalException = useMutation({
    mutationFn: ({ candidateId, evidenceReference }: { candidateId: string; evidenceReference: string }) =>
      apiRequest<TaxFiscalDocument>(
        token,
        `/tax/periods/${activePeriodId}/historical-tax-candidates/${candidateId}/approve`,
        {
          method: 'POST',
          headers: { 'Idempotency-Key': idempotencyKey('tax-historical-exception') },
          body: JSON.stringify({ confirmed: true, evidenceReference }),
        },
      ),
    onSuccess: () => {
      setGeneratedAnnex(null)
      void queryClient.invalidateQueries({ queryKey: ['tax'] })
    },
  })

  function confirmHistoricalException(candidate: HistoricalTaxCandidate) {
    const evidenceReference = exceptionEvidence[candidate.id]?.trim() ?? ''
    if (evidenceReference.length < 8) return
    const confirmed = window.confirm(
      `¿Aprobar la factura ${candidate.documentNumber} solo para IVA y ATS?\n\n` +
      'El XML original seguirá marcado como faltante. No se enviará la factura al SRI ni se tocará Cartera.',
    )
    if (confirmed) approveHistoricalException.mutate({ candidateId: candidate.id, evidenceReference })
  }

  // Trae las ventas desde las facturas que IAERP ya emitió y autorizó, para no
  // tener que descargarlas del portal y volverlas a subir.
  const importIssued = useMutation({
    mutationFn: (periodId: string) =>
      apiRequest<TaxOwnDocumentsResult>(token, `/tax/periods/${periodId}/import-issued`, {
        method: 'POST',
        headers: { 'Idempotency-Key': idempotencyKey('tax-import-issued') },
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['tax'] })
    },
  })

  const recoverXml = useMutation({
    mutationFn: (periodId: string) =>
      apiRequest<TaxXmlRecoveryJob>(token, `/tax/periods/${periodId}/xml-recovery`, {
        method: 'POST',
        headers: { 'Idempotency-Key': idempotencyKey('tax-xml-recovery') },
      }),
    onSuccess: (job) => {
      queryClient.setQueryData(['tax', tenantId, 'xml-recovery', job.taxPeriodId], job)
      void queryClient.invalidateQueries({ queryKey: ['tax', tenantId] })
    },
  })

  const updatePeriodStatus = useMutation({
    mutationFn: async ({ periodId, targetStatus, receipt }: {
      periodId: string
      targetStatus: 'LISTO_DECLARAR' | 'DECLARADO'
      receipt?: File
    }) => {
      let externalFilingEvidenceId: string | undefined
      if (receipt) {
        const body = new FormData()
        body.append('file', receipt)
        body.append('taxPeriodId', periodId)
        body.append('origin', 'ACUSE_IVA_SRI')
        const evidence = await apiRequest<TaxEvidence>(token, '/tax/evidence', {
          method: 'POST',
          headers: { 'Idempotency-Key': idempotencyKey('tax-iva-receipt') },
          body,
        })
        externalFilingEvidenceId = evidence.id
      }
      return apiRequest<TaxPeriod>(token, `/tax/periods/${periodId}/status`, {
        method: 'POST',
        headers: { 'Idempotency-Key': idempotencyKey('tax-period-status') },
        body: JSON.stringify({ targetStatus, confirmed: true, externalFilingEvidenceId }),
      })
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['tax'] })
    },
  })

  function confirmPeriodStatus(targetStatus: 'LISTO_DECLARAR' | 'DECLARADO', receipt?: File) {
    if (!activePeriodId || !activePeriod) return
    const message = receipt
      ? `¿Confirmas que el PDF es el acuse de IVA presentado al SRI para ${monthName(activePeriod.month)} de ${activePeriod.year} e incluye las operaciones revisadas?`
      : targetStatus === 'DECLARADO'
      ? '¿Confirmas que esta declaración ya fue presentada al SRI?'
      : '¿Confirmas que revisaste la evidencia y los valores del periodo?'
    if (window.confirm(message)) {
      updatePeriodStatus.mutate({ periodId: activePeriodId, targetStatus, receipt })
    }
  }

  const issuesQuery = useQuery({
    queryKey: ['tax', tenantId, 'annex-issues', generatedAnnex?.id],
    queryFn: () => apiRequest<Array<{ id: string; status: string; severity: string; lineNumber?: number | null; columnNumber?: number | null; message: string }>>(
      token,
      `/tax/annexes/${generatedAnnex?.id}/issues`,
    ),
    enabled: Boolean(generatedAnnex?.id),
  })

  async function copyValue(field: string, value: string) {
    try {
      await navigator.clipboard.writeText(value)
      setCopiedField(field)
      window.setTimeout(() => setCopiedField(null), 1500)
    } catch {
      // Si el navegador bloquea el portapapeles, el valor sigue visible.
    }
  }

  function confirmReviewedValue(fieldCode: string) {
    const message = fieldCode === '564'
      ? 'Confirma que el crédito tributario coincide con tu contabilidad o con el factor de proporcionalidad del SRI antes de copiarlo.'
      : 'Confirma que estas compras dan derecho a crédito tributario y no corresponden a activos fijos ni a compras sin derecho a crédito antes de copiar el valor.'
    return window.confirm(message)
  }

  function renderDocument(document: TaxFiscalDocument) {
    return (
      <article className="tax-document-card" key={document.id}>
        <header className="tax-document-header">
          <div>
            <span className="tax-document-direction">
              {document.direction === 'EMITIDO' ? 'Emitido' : 'Recibido'}
            </span>
            <h3>{DOCUMENT_TYPE_LABELS[document.docType] ?? document.docType} · {document.issueDate}</h3>
            <p>{document.counterpartyName ?? document.counterpartyIdentification ?? 'Sin contraparte'}</p>
            {(document.analyticAssignments ?? []).length ? <p className="tax-document-tags">{document.analyticAssignments.map((assignment) => `${assignment.classificationName}: ${assignment.path.map((part) => part.name).join(' / ')}`).join(' · ')}</p> : null}
          </div>
          {document.cancelledAt ? (
            <ErpStatusBadge tone="neutral">Anulado</ErpStatusBadge>
          ) : document.isPreliminary ? (
            <ErpStatusBadge tone="warning">Preliminar</ErpStatusBadge>
          ) : (
            <ErpStatusBadge tone="success">Confirmado</ErpStatusBadge>
          )}
        </header>

        <dl className="tax-document-amounts">
          <div><dt>Base</dt><dd>${document.subtotal}</dd></div>
          <div><dt>IVA</dt><dd>${document.taxTotal}</dd></div>
          <div className="tax-document-total"><dt>Total</dt><dd>${document.total}</dd></div>
        </dl>

        <div className="tax-document-identifiers">
          <div>
            <span>ID IAERP</span>
            <code>{document.id}</code>
            <ErpButton
              variant="ghost"
              aria-label={`Copiar ID IAERP ${document.id}`}
              onClick={() => void copyValue(`document-${document.id}`, document.id)}
            >
              {copiedField === `document-${document.id}` ? 'Copiado' : 'Copiar ID'}
            </ErpButton>
          </div>
          <div>
            <span>Clave SRI</span>
            <code>{document.accessKey ?? 'Sin clave en la evidencia'}</code>
          </div>
          <div>
            <span>Forma de pago</span>
            <strong>
              {(document.paymentMethods ?? []).map((method) => (
                method === '20' ? 'Transferencia' : `Código ${method}`
              )).join(', ') || 'Sin respaldo XML'}
            </strong>
          </div>
        </div>

        <div className="tax-document-actions">
          <ErpButton
            variant="ghost"
            aria-expanded={openDossierId === document.id}
            aria-label={`Ver historia del comprobante ${document.accessKey ?? document.id}`}
            onClick={() =>
              setOpenDossierId(openDossierId === document.id ? null : document.id)
            }
          >
            {openDossierId === document.id ? 'Ocultar historia' : 'Ver historia'}
          </ErpButton>
        </div>
        {openDossierId === document.id ? (
          <div className="tax-document-dossier">
            {dossierQuery.isPending ? (
              <p className="fine-print">Cargando historia…</p>
            ) : dossierQuery.data ? (
              <DossierView dossier={dossierQuery.data} />
            ) : (
              <p className="form-error">
                {dossierQuery.error?.message ?? 'No se pudo cargar la historia.'}
              </p>
            )}
          </div>
        ) : null}
      </article>
    )
  }

  const summary = ivaQuery.data
  const incomplete = summary?.isPreliminary && summary.status !== 'DECLARADO'
  const hasCredit = Number(summary?.amounts.creditoAFavor ?? '0') > 0
  const ivaBalance = hasCredit ? summary?.amounts.creditoAFavor : summary?.amounts.saldoAPagar
  function focusMonthPanel(id: string) {
    const panel = document.getElementById(id)
    panel?.focus({ preventScroll: true })
    panel?.scrollIntoView({ block: 'start' })
  }

  const pendingReceived = (documentsQuery.data ?? []).filter(document =>
    document.direction === 'RECIBIDO' && document.isPreliminary,
  )
  const pendingRetentions = pendingReceived.filter(document => document.docType === 'RETENCION').length
  const canSearchSri = canWrite && summary?.status !== 'DECLARADO' && pendingReceived.some(document => document.accessKey)
  const pasteFields = summary?.fields.filter((field) => field.isPaste) ?? []
  const controlFields = summary?.fields.filter((field) => !field.isPaste) ?? []

  // Los periodos se agrupan por año, como pidió el usuario.
  const periodsByYear = useMemo(() => {
    const grouped = new Map<number, TaxPeriod[]>()
    for (const period of periods) {
      const list = grouped.get(period.year) ?? []
      list.push(period)
      grouped.set(period.year, list)
    }
    return [...grouped.entries()].sort((a, b) => b[0] - a[0])
  }, [periods])

  const documentGroups = useMemo(() => {
    const documents = documentsQuery.data ?? []
    const definitions = [
      {
        key: 'sales',
        title: 'Ventas emitidas',
        description: 'Facturas y notas emitidas por la empresa.',
        matches: (document: TaxFiscalDocument) => document.direction === 'EMITIDO' && !document.isIssuedPurchase && !['RETENCION', 'LIQUIDACION'].includes(document.docType),
      },
      {
        key: 'issued-purchase-settlements',
        title: 'Liquidaciones de compra emitidas y sus notas',
        description: 'Sustentos de compra por conciliar con el formulario 104 y el ATS.',
        matches: (document: TaxFiscalDocument) => document.isIssuedPurchase ?? (document.direction === 'EMITIDO' && document.docType === 'LIQUIDACION'),
      },
      {
        key: 'purchases',
        title: 'Compras recibidas',
        description: 'Total con IVA por proveedor, de mayor a menor. Las notas de crédito se restan.',
        matches: (document: TaxFiscalDocument) => document.direction === 'RECIBIDO' && document.docType !== 'RETENCION',
      },
      {
        key: 'retentions',
        title: 'Retenciones recibidas',
        description: 'Retenciones de IVA, renta e ISD con el detalle de cada comprobante.',
        matches: (document: TaxFiscalDocument) => document.direction === 'RECIBIDO' && document.docType === 'RETENCION',
      },
    ]
    const assigned = new Set<string>()
    const groups = definitions.map((definition) => {
      const items = documents.filter((document) => definition.matches(document))
      items.forEach((document) => assigned.add(document.id))
      return { ...definition, items }
    })
    const otherItems = documents.filter((document) => !assigned.has(document.id))
    if (otherItems.length > 0) {
      groups.push({
        key: 'other',
        title: 'Otros documentos',
        description: 'Documentos que requieren una clasificación distinta.',
        matches: () => false,
        items: otherItems,
      })
    }
    return groups
  }, [documentsQuery.data])

  const purchaseSuppliers = useMemo(
    () => groupPurchasesBySupplier(documentGroups.find(group => group.key === 'purchases')?.items ?? []),
    [documentGroups],
  )

  const visibleDocumentGroups = useMemo(() => {
    if (!groupByClassificationId) return documentGroups
    const classification = (classificationsQuery.data ?? []).find((item) => item.id === groupByClassificationId)
    if (!classification) return documentGroups
    const groups = new Map<string, TaxFiscalDocument[]>()
    documentGroups.flatMap((group) => group.items).forEach((document) => {
      const assignment = (document.analyticAssignments ?? []).find(
        (item) => item.classificationId === groupByClassificationId,
      )
      const name = assignment ? assignment.path.map((part) => part.name).join(' / ') : 'Sin clasificar'
      groups.set(name, [...(groups.get(name) ?? []), document])
    })
    return [...groups.entries()].map(([name, items]) => ({
      key: `${classification.id}-${name}`,
      title: name,
      description: `${classification.name} · agrupación de solo lectura para revisar el periodo.`,
      matches: () => false,
      items,
    }))
  }, [classificationsQuery.data, documentGroups, groupByClassificationId])

  return (
    <>
      <ErpPageHeader
        eyebrow="Obligaciones SRI"
        title="Tributario"
        subtitle="Separa los documentos de meses con IVA presentado de los meses aún abiertos."
      />

      <div className="tax-section-tabs"><ErpToolbar ariaLabel="Secciones de Tributario">
        <ErpTabs ariaLabel="Secciones de Tributario" idPrefix="tax-tab" value={tab} onChange={setTab}
          tabs={[{ value: 'year', label: 'Resumen anual' }, { value: 'month', label: 'Declaración mensual' }, { value: 'retentions', label: 'Retenciones' }]} />
      </ErpToolbar></div>
      {tab !== 'month' ? <ErpToolbar ariaLabel="Ejercicio tributario"><AnnualYearSelect label="Año fiscal" year={year} onChange={next => {
        setYear(next)
        setIncomeTaxScenario('NONE')
        setManualRate('')
        setDraftRate('')
      }} /></ErpToolbar> : null}

      <div role="tabpanel" id="tax-panel-year" aria-labelledby="tax-tab-year" hidden={tab !== 'year'}>
        <section className="annual-control" aria-label="Resultado documental de IAERP">
          <div className="annual-control-head">
            <h2>Movimientos de IAERP · {year}</h2>
            <label>Escenario de renta
              <select value={incomeTaxScenario} onChange={event => {
                setIncomeTaxScenario(event.target.value as 'NONE' | '25' | 'CUSTOM')
                setManualRate('')
                setDraftRate('')
              }}>
                <option value="NONE">Sin tarifa</option>
                <option value="25">25 % · sociedades, régimen general</option>
                <option value="CUSTOM">Otra tarifa fija</option>
              </select>
            </label>
            {incomeTaxScenario === 'CUSTOM' && <form onSubmit={event => {
              event.preventDefault()
              setManualRate(draftRate)
            }}>
              <label>Tarifa fija (%)
                <input type="number" min="0.01" max="100" step="0.01" required value={draftRate}
                  onChange={event => { setDraftRate(event.target.value); setManualRate('') }} />
              </label>
              <ErpButton type="submit">Aplicar</ErpButton>
            </form>}
          </div>
          {dashboardQuery.isPending ? <p role="status">Consultando el año…</p> :
            dashboardQuery.error ? <p role="alert">No se pudo calcular el resultado anual. <ErpButton onClick={() => void dashboardQuery.refetch()}>Reintentar</ErpButton></p> :
            annual && annual.year === year ? <>
              <dl className="annual-totals">
                <div><dt>Ventas sin IVA</dt><dd>{formatDashboardCurrency(annual.salesBase)}</dd></div>
                <div><dt>Compras totales (base)</dt><dd>{annual.documentedPurchasesBase == null ? 'Sin dato' : formatDashboardCurrency(annual.documentedPurchasesBase)}</dd></div>
                <div><dt>Ventas − compras</dt><dd>{annual.documentaryDifference == null ? 'Sin dato' : formatDashboardCurrency(annual.documentaryDifference)}</dd></div>
              </dl>
              <p className="fine-print">Importes sin IVA por fecha de emisión. Incluye ventas de Facturación, compras sin clasificar, preliminares y liquidaciones emitidas. Excluye cuentas manuales sin comprobante fiscal. La diferencia no equivale a utilidad fiscal.</p>
              {annual.preliminaryDocumentCount > 0 && <p className="fine-print">Corte parcial · {annual.preliminaryDocumentCount} comprobante(s) preliminares.</p>}
              {annual.projectedEstimatedIncomeTax != null && annual.projectedEstimatedBalance != null && appliedRate && <>
                <dl className="annual-totals annual-estimate">
                  <div><dt>Ventas − deducibles confirmadas</dt><dd>{formatDashboardCurrency(annual.resultBeforeAdjustments)}</dd></div>
                  <div><dt>Renta estimada al {appliedRate} %</dt><dd>{formatDashboardCurrency(annual.projectedEstimatedIncomeTax)}</dd></div>
                  <div><dt>Retenciones de renta</dt><dd>{formatDashboardCurrency(annual.incomeTaxWithheld)}</dd></div>
                  <div><dt>{annual.projectedEstimatedBalance.startsWith('-') ? 'Posible saldo a favor' : 'Posible pago'}</dt><dd>{formatDashboardCurrency(annual.projectedEstimatedBalance.replace(/^-/, ''))}</dd></div>
                </dl>
                <p className="fine-print">Simulación antes de conciliación tributaria. Compras recibidas por revisar · {formatDashboardCurrency(annual.pendingReviewPurchasesBase)}. Las liquidaciones emitidas y sus notas solo cuentan en el control documental. No aplica a tablas progresivas ni a regímenes sobre ingresos brutos.</p>
              </>}
            </> : <p className="fine-print">Sin información documental para este ejercicio.</p>}
        </section>
        <AnnualFiledTable token={token} tenantId={tenantId} year={year} active={tab === 'year'} />
        <details className="tax-tools-disclosure tax-model-disclosure">
          <summary>Ver control y escenario de IAERP</summary>
          <p className="fine-print">Este control usa documentos de IAERP. No sustituye los valores del Formulario 104 presentado.</p>
      <section id="tax-income-pulse" className="tax-income-pulse" aria-label="Renta estimada">
        <ErpPanel title={`Renta estimada · ${dashboardQuery.data?.annual?.year ?? activePeriod?.year ?? ''}`}>
          {dashboardQuery.isPending ? <p className="fine-print" aria-busy="true">Calculando el avance anual…</p> : null}
          {dashboardQuery.error ? <p className="form-error" role="alert">{dashboardQuery.error.message}</p> : null}
          {dashboardQuery.data?.annual ? (
            <>
              <div className="tax-income-heading">
                <div>
                  <span>Corte documental</span>
                  <strong>{dashboardQuery.data.annual.declaredMonthCount} mes(es) con IVA presentado</strong>
                </div>
                <ErpStatusBadge tone={dashboardQuery.data.annual.declaredMonthCount > 0 ? 'success' : 'warning'}>
                  {dashboardQuery.data.annual.lastDeclaredMonth
                    ? `Hasta ${monthName(dashboardQuery.data.annual.lastDeclaredMonth)}`
                    : 'Sin IVA presentado'}
                </ErpStatusBadge>

              </div>
              <ErpMetricGrid ariaLabel="Corte documental y proyección anual">
                <article className="metric-card">
                  <span>Resultado parcial de meses con IVA presentado</span>
                  <strong>{formatDashboardCurrency(dashboardQuery.data.annual.declaredResultBeforeAdjustments)}</strong>
                  <p>Ventas menos compras deducibles de esos meses; es un cálculo vivo, no la declaración anual de renta.</p>
                </article>
                <article className="metric-card">
                  <span>Impuesto referencial sobre meses con IVA presentado</span>
                  <strong>{dashboardQuery.data.annual.declaredEstimatedIncomeTax === null ? 'Elige una tarifa' : formatDashboardCurrency(dashboardQuery.data.annual.declaredEstimatedIncomeTax)}</strong>
                  <p>{dashboardQuery.data.annual.estimateReason}</p>
                </article>
                <article className="metric-card tax-income-projection">
                  <span>{dashboardQuery.data.annual.projectedEstimatedBalance === null ? 'Resultado proyectado antes de ajustes' : 'Saldo estimado del año'}</span>
                  <strong>{dashboardQuery.data.annual.projectedEstimatedBalance === null
                    ? formatDashboardCurrency(dashboardQuery.data.annual.resultBeforeAdjustments)
                    : formatDashboardCurrency(dashboardQuery.data.annual.projectedEstimatedBalance)}</strong>
                  <p>{dashboardQuery.data.annual.projectedEstimatedBalance === null
                    ? 'Incluye meses abiertos; falta elegir una tarifa y hacer la conciliación.'
                    : 'Impuesto del escenario menos retenciones registradas. Positivo: posible pago; negativo: posible saldo a favor.'}</p>
                </article>
              </ErpMetricGrid>
              <div className="tax-income-formula" role="note">
                <span>Meses con IVA presentado</span>
                <strong>{formatDashboardCurrency(dashboardQuery.data.annual.declaredSalesBase)}</strong>
                <span>ventas −</span>
                <strong>{formatDashboardCurrency(dashboardQuery.data.annual.declaredDeductiblePurchasesBase)}</strong>
                <span>compras deducibles =</span>
                <strong>{formatDashboardCurrency(dashboardQuery.data.annual.declaredResultBeforeAdjustments)}</strong>
              </div>
            </>
          ) : null}
        </ErpPanel>
      </section>

        <section id="tax-section-year" className="tax-onepage-section" aria-labelledby="tax-year-title">
          <h2 id="tax-year-title" className="tax-section-title">Detalle del año fiscal</h2>
          <ErpPanel title={`Año fiscal ${dashboardQuery.data?.annual?.year ?? activePeriod?.year ?? ''}`}>
            {dashboardQuery.isPending ? <p className="fine-print">Calculando el avance anual…</p> : null}
            {dashboardQuery.error ? <p className="form-error" role="alert">{dashboardQuery.error.message}</p> : null}
            {dashboardQuery.data?.annual ? (
              <>
                <p className="fine-print">Este corte usa documentos de meses con IVA marcado como presentado. Se recalcula si cambian los documentos o su clasificación y no sustituye la declaración anual de renta.</p>
                <ErpMetricGrid ariaLabel="Resumen del año fiscal">
                  <article className="metric-card"><span>Ventas · meses con IVA presentado</span><strong>{formatDashboardCurrency(dashboardQuery.data.annual.declaredSalesBase)}</strong></article>
                  <article className="metric-card"><span>Compras deducibles · meses con IVA presentado</span><strong>{formatDashboardCurrency(dashboardQuery.data.annual.declaredDeductiblePurchasesBase)}</strong></article>
                  <article className="metric-card"><span>Impuesto del escenario</span><strong>{dashboardQuery.data.annual.declaredEstimatedIncomeTax === null ? 'Elige una tarifa' : formatDashboardCurrency(dashboardQuery.data.annual.declaredEstimatedIncomeTax)}</strong></article>
                  <article className="metric-card"><span>Proyección del resultado</span><strong>{formatDashboardCurrency(dashboardQuery.data.annual.resultBeforeAdjustments)}</strong></article>
                  <article className="metric-card"><span>Compras no deducibles</span><strong>{formatDashboardCurrency(dashboardQuery.data.annual.nonDeductiblePurchasesBase)}</strong></article>
                  <article className="metric-card tax-annual-attention">
                    <span>Compras por revisar</span>
                    <strong>{formatDashboardCurrency(dashboardQuery.data.annual.pendingReviewPurchasesBase)}</strong>
                    <p>{dashboardQuery.data.annual.pendingReviewDocumentCount} documento(s)</p>
                  </article>
                </ErpMetricGrid>
                <ErpDataTable
                  ariaLabel={`Avance mensual del año fiscal ${dashboardQuery.data.annual.year}`}
                  className="annual-ledger"
                  rows={dashboardQuery.data.annual.months}
                  footerCells={[
                    'Total anual', 'IAERP', formatDashboardCurrency(dashboardQuery.data.annual.salesBase),
                    dashboardQuery.data.annual.documentedPurchasesBase == null ? '—' : formatDashboardCurrency(dashboardQuery.data.annual.documentedPurchasesBase),
                    dashboardQuery.data.annual.documentaryDifference == null ? '—' : formatDashboardCurrency(dashboardQuery.data.annual.documentaryDifference),
                    formatDashboardCurrency(dashboardQuery.data.annual.deductiblePurchasesBase),
                    formatDashboardCurrency(dashboardQuery.data.annual.incomeTaxWithheld),
                  ]}
                  rowKey={(month) => String(month.month)}
                  columns={[
                    { header: 'Mes', mobileLabel: 'Mes', cell: (month) => <>{monthName(month.month)}</> },
                    { header: 'Estado', mobileLabel: 'Estado', cell: (month) => <ErpStatusBadge tone={month.isDeclared ? 'success' : 'neutral'}>{month.isDeclared ? 'IVA presentado' : 'Mes abierto'}</ErpStatusBadge> },
                    { header: 'Ventas', mobileLabel: 'Ventas', cell: (month) => <>{formatDashboardCurrency(month.salesBase)}</> },
                    { header: 'Compras', mobileLabel: 'Compras', cell: month => month.documentedPurchasesBase == null ? '—' : formatDashboardCurrency(month.documentedPurchasesBase) },
                    { header: 'Ventas − compras', mobileLabel: 'Ventas − compras', cell: month => month.documentaryDifference == null ? '—' : formatDashboardCurrency(month.documentaryDifference) },
                    { header: 'Compras deducibles', mobileLabel: 'Compras deducibles', cell: (month) => <>{formatDashboardCurrency(month.deductiblePurchasesBase)}</> },
                    { header: 'Retención de renta', mobileLabel: 'Retención de renta', cell: (month) => <>{formatDashboardCurrency(month.incomeTaxWithheld)}</> },
                  ]}
                />
                <div className="tax-annual-limitations" role="note" aria-label="Límites del cálculo anual">
                  <strong>Qué falta para estimar el impuesto</strong>
                  <ul>{dashboardQuery.data.annual.limitations.map((item) => <li key={item}>{item}</li>)}</ul>
                </div>
              </>
            ) : null}
          </ErpPanel>
        </section>

        </details>
      </div>
      <div role="tabpanel" id="tax-panel-month" aria-labelledby="tax-tab-month" hidden={tab !== 'month'}>
      <section id="tax-section-month" className="tax-onepage-section" aria-labelledby="tax-month-title">
        <h2 id="tax-month-title" className="sr-only">Mes y declaración</h2>
        {periodsQuery.isPending ? <p aria-busy="true">Consultando los períodos de IVA…</p> :
          periodsQuery.error ? <p className="form-error" role="alert">No se pudieron consultar los períodos. <ErpButton variant="ghost" onClick={() => void periodsQuery.refetch()}>Reintentar</ErpButton></p> :
          activePeriod ? (
            <details ref={periodPickerRef} className="tax-tools-disclosure tax-period-picker">
              <summary>
                <strong>{monthName(activePeriod.month)} {activePeriod.year}</strong>
                <span>Cambiar período</span>
              </summary>
              <div className="tax-periods">
                {periodsByYear.map(([periodYear, yearPeriods]) => (
                  <div key={periodYear} className="tax-year-group">
                    <p className="tax-year-label">{periodYear}</p>
                    <div className="tax-period-list">
                      {yearPeriods.sort((a, b) => b.month - a.month).map(period => (
                        <button
                          key={period.id}
                          type="button"
                          className={`tax-period ${period.id === activePeriodId ? 'active' : ''}`}
                          aria-pressed={period.id === activePeriodId}
                          onClick={() => {
                            setSelectedPeriodId(period.id)
                            const picker = periodPickerRef.current
                            if (picker) {
                              picker.open = false
                              picker.querySelector('summary')?.focus()
                            }
                          }}
                        >
                          <strong>{monthName(period.month)}</strong>
                          <ErpStatusBadge tone={STATUS_TONES[period.status] ?? 'neutral'}>
                            {STATUS_LABELS[period.status] ?? period.status}
                          </ErpStatusBadge>
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </details>
          ) : <ErpEmptyState title="Sin periodos" description="El primer archivo del SRI crea el período según la fecha de emisión de sus comprobantes." />}
        {activePeriod && ivaQuery.isPending && <p aria-busy="true">Consultando el IVA del período…</p>}
        {ivaQuery.error && <p className="form-error" role="alert">No se pudo consultar el IVA. <ErpButton variant="ghost" onClick={() => void ivaQuery.refetch()}>Reintentar</ErpButton></p>}
        {summary && (
          <section className="tax-close" aria-label="Cierre mensual de IVA">
            <div className="tax-close-state">
              <ErpStatusBadge tone={incomplete ? 'warning' : STATUS_TONES[summary.status] ?? 'neutral'}>
                {incomplete ? 'Revisión pendiente' : STATUS_LABELS[summary.status] ?? summary.status}
              </ErpStatusBadge>
              <span>{summary.isPreliminary ? 'Cálculo parcial de IAERP' : 'Cálculo de IAERP'}</span>
              {summary.isPreliminary && summary.pendingPurchaseCount > 0 && (
                <span>{summary.pendingPurchaseCount === 1 ? '1 compra sin XML' : `${summary.pendingPurchaseCount} compras sin XML`}</span>
              )}
            </div>
            <div className="tax-close-balance">
              <span>{hasCredit ? 'IVA propio a favor' : 'IVA propio por pagar'}</span>
              <strong>{ivaBalance == null ? 'Sin dato' : formatDashboardCurrency(ivaBalance)}</strong>
            </div>
            <nav aria-label="Ir al detalle del período">
              <ErpButton variant="ghost" onClick={() => focusMonthPanel('tax-month-totals')}>Ver desglose</ErpButton>
              <ErpButton variant="ghost" onClick={() => focusMonthPanel('tax-month-documents')}>Ver respaldos</ErpButton>
              <ErpButton variant="secondary" onClick={() => focusMonthPanel('tax-month-form')}>Ir al 104</ErpButton>
            </nav>
          </section>
        )}

      {canWrite && <details ref={uploadDisclosureRef} className="tax-tools-disclosure tax-upload-disclosure">
        <summary>Cargar comprobantes del SRI</summary>
      <ErpPanel title="Cargar comprobantes del SRI">
        <div className="tax-upload">
          <label>
            Archivos del mes (XML, TXT o ZIP · hasta 50)
            <input
              ref={evidenceInputRef}
              type="file"
              accept=".xml,.txt,.zip,.pdf"
              multiple
              onChange={(event) => {
                setSelectedFiles(Array.from(event.target.files ?? []))
                previewBulk.reset()
                applyBulk.reset()
              }}
            />
          </label>
          <p className="fine-print">
            Puedes elegir juntos los reportes de facturas, notas de crédito y retenciones.
            IAERP usará sus claves para buscar cada XML autorizado.
          </p>
          <ErpButton
            variant="primary"
            disabled={selectedFiles.length === 0 || previewBulk.isPending}
            onClick={() => previewBulk.mutate(selectedFiles)}
          >
            {previewBulk.isPending ? 'Revisando…' : 'Revisar carga'}
          </ErpButton>
        </div>
        {selectedFiles.length > 0 ? (
          <p className="fine-print">
            {selectedFiles.length} archivo{selectedFiles.length === 1 ? '' : 's'} seleccionado
            {selectedFiles.length === 1 ? '' : 's'}. Se revisa primero; nada se guarda hasta
            que confirmes.
          </p>
        ) : null}
        {previewBulk.error ? (
          <p className="form-error" role="alert">{previewBulk.error.message}</p>
        ) : null}
        {applyBulk.error ? (
          <p className="form-error" role="alert">{applyBulk.error.message}</p>
        ) : null}

        {bulkResult ? (
          <div className="tax-bulk" aria-live="polite">
            <p className="tax-subhead">
              {applyBulk.data ? 'Carga confirmada' : 'Previo: esto es lo que se cargará'}
            </p>
            <p className="fine-print">
              {Object.entries(bulkResult.periods)
                .map(([period, count]) => `${period}: ${count} comprobante(s)`)
                .join(' · ') || 'Sin comprobantes reconocidos.'}
              {bulkResult.errors > 0 ? ` · ${bulkResult.errors} con problema` : ''}
            </p>
            <ErpDataTable
          ariaLabel="Detalle de la carga"
          rows={bulkResult.items}
          rowKey={(item, index) => `${item.filename}-${item.accessKey ?? index}`}
          columns={[
            { header: 'Archivo', cell: (item) => (<>{item.filename}
                        {item.sourceArchive ? (
                          <small> · en {item.sourceArchive}</small>
                        ) : null}</>) },
            { header: 'Tipo', cell: (item) => (<>{item.docType ?? '—'}</>) },
            { header: 'Sentido', cell: (item) => (<>{item.direction === 'EMITIDO' ? '↑ Emitido' : item.direction === 'RECIBIDO' ? '↓ Recibido' : '—'}</>) },
            { header: 'Emisión', cell: (item) => (<>{item.issueDate ?? '—'}</>) },
            { header: 'Periodo', cell: (item) => (<>{item.periodYear && item.periodMonth
                          ? `${monthName(item.periodMonth)} ${item.periodYear}`
                          : '—'}</>) },
            { header: 'Contraparte', cell: (item) => (<>{item.counterpartyName ?? item.counterpartyIdentification ?? '—'}</>) },
            { header: 'Total', cell: (item) => (<>{item.total ?? '—'}</>) },
            { header: 'Estado', cell: (item) => (<>{item.status === 'ERROR' ? (
                          <ErpStatusBadge tone="danger">{item.error ?? 'Error'}</ErpStatusBadge>
                        ) : item.status === 'DUPLICADO' ? (
                          <ErpStatusBadge tone="neutral">Ya cargado · se validará de nuevo</ErpStatusBadge>
                        ) : (
                          <ErpStatusBadge tone="success">Listo</ErpStatusBadge>
                        )}</>) },
          ]}
        />

            {applyBulk.data ? (
              <p className="tax-ingest-result" role="status">
                Registrados: {applyBulk.data.created} nuevo(s) · {applyBulk.data.updated}{' '}
                actualizado(s)
                {applyBulk.data.retentionsApplied > 0
                  ? ` · ${applyBulk.data.retentionsApplied} retención(es) aplicada(s) a cartera`
                  : ''}
              </p>
            ) : (
              <div className="tax-bulk-actions">
                {bulkResult.retentionCount > 0 ? (
                  <label className="tax-checkbox">
                    <input
                      type="checkbox"
                      checked={applyRetentions}
                      onChange={(event) => setApplyRetentions(event.target.checked)}
                    />
                    Aplicar {bulkResult.retentionCount} retención(es) a cartera
                  </label>
                ) : null}
                <ErpButton
                  variant="primary"
                  disabled={applyBulk.isPending}
                  onClick={() => applyBulk.mutate(selectedFiles)}
                >
                  {applyBulk.isPending ? 'Cargando…' : 'Confirmar carga'}
                </ErpButton>
              </div>
            )}
            {bulkResult.notes.map((note) => (
              <p key={note} className="fine-print">{note}</p>
            ))}
          </div>
        ) : null}

        <p className="fine-print">
          Cada archivo se clasifica por su contenido y se ubica en el periodo de su fecha
          real de emisión. Los PDF se guardan como respaldo, pero sus valores no se leen:
          para el detalle carga el XML autorizado.
        </p>
      </ErpPanel>

      </details>}
      {summary ? (
        <>
          {importIssued.data ? (
            <div className="tax-ingest-result" role="status">
              <p>
                Ventas propias importadas: {importIssued.data.created} nueva(s) ·{' '}
                {importIssued.data.updated} actualizada(s)
                {importIssued.data.skipped > 0 ? ` · ${importIssued.data.skipped} sin importar` : ''}
              </p>
              {importIssued.data.notes.map((note) => (
                <p key={note} className="fine-print">{note}</p>
              ))}
            </div>
          ) : null}
          {importIssued.error ? (
            <p className="form-error" role="alert">{importIssued.error.message}</p>
          ) : null}

          {summary.isPreliminary ? (
            <div className="tax-readiness tax-readiness-pending" role="alert">
              <div>
                <strong>{summary.status === 'DECLARADO' ? 'Declaración registrada. El cálculo interno sigue parcial.' : 'Aún no está listo para declarar.'}</strong>
                {summary.pendingPurchaseCount > 0 ? <p>
                  Carga los XML autorizados para separar las bases por tarifa.
                </p> : null}
                {!canWrite && pendingReceived.length > 0 && <p>Tu acceso a la recuperación de XML es de solo lectura.</p>}
                {pendingRetentions > 0 && <p>
                  Retenciones recibidas pendientes de XML: {pendingRetentions}.
                </p>}
                <ul>
                  {summary.preliminaryReasons.map((reason) => (
                    <li key={reason}>{reason}</li>
                  ))}
                </ul>
              </div>
              {canWrite && (summary.pendingPurchaseCount > 0 || pendingReceived.length > 0) ? (
                <div className="tax-readiness-actions">
                  {canSearchSri && <ErpButton
                    variant="primary"
                    disabled={
                      recoverXml.isPending ||
                      xmlRecoveryQuery.data?.status === 'QUEUED' ||
                      xmlRecoveryQuery.data?.status === 'RUNNING'
                    }
                    onClick={() => activePeriodId && recoverXml.mutate(activePeriodId)}
                  >
                    {recoverXml.isPending || xmlRecoveryQuery.data?.status === 'QUEUED'
                      ? 'Preparando…'
                      : xmlRecoveryQuery.data?.status === 'RUNNING'
                        ? 'Buscando XML…'
                        : 'Completar XML desde el SRI'}
                  </ErpButton>}
                  <ErpButton
                    variant="secondary"
                    onClick={() => {
                      if (uploadDisclosureRef.current) uploadDisclosureRef.current.open = true
                      requestAnimationFrame(() => {
                        evidenceInputRef.current?.scrollIntoView({ block: 'center' })
                        evidenceInputRef.current?.focus()
                      })
                    }}
                  >
                    Cargar XML o ZIP
                  </ErpButton>
                </div>
              ) : null}
            </div>
          ) : (
            <div className="tax-readiness tax-readiness-ready" role="status">
              <strong>Desglose por tarifa completo.</strong>
              <p>{summary.status === 'DECLARADO'
                ? 'IVA registrado como presentado. Consulta los valores declarados en el resumen anual.'
                : summary.requiresExternalReview
                  ? 'Revisa la presentación externa y adjunta el acuse de IVA.'
                  : 'Revisa los casilleros y el crédito tributario antes de declarar.'}</p>
            </div>
          )}

          {recoverXml.error ? (
            <p className="form-error" role="alert">{recoverXml.error.message}</p>
          ) : null}
          {xmlRecoveryQuery.data ? (
            <div className="tax-recovery-status" role="status" aria-live="polite">
              <strong>
                {xmlRecoveryQuery.data.status === 'COMPLETED'
                  ? 'Última búsqueda en el SRI terminada.'
                  : 'Buscando comprobantes autorizados en el SRI…'}
              </strong>
              <p>
                {xmlRecoveryQuery.data.processedCount} de {xmlRecoveryQuery.data.totalCount} revisados
                {' · '}{xmlRecoveryQuery.data.recoveredCount} recuperados
                {' · '}{xmlRecoveryQuery.data.unavailableCount} no disponibles
                {' · '}{recoveryOtherFailures} con error
                {recoveryReceiverMismatches > 0 && <> · {recoveryReceiverMismatches} con otro receptor</>}
              </p>
              {blockedReceiverCount > 0 && <p className="fine-print">
                {blockedReceiverCount} comprobante(s) del período excluidos. El XML autorizado identifica
                a otro receptor. Estos comprobantes quedan fuera del 104 y de futuras búsquedas.
              </p>}
              {xmlRecoveryQuery.data.status === 'COMPLETED' &&
              (xmlRecoveryQuery.data.unavailableCount > 0 || recoveryOtherFailures > 0) ? (
                <>
                  <p className="fine-print">
                    {canSearchSri
                      ? 'Puedes volver a consultar los pendientes con «Completar XML desde el SRI» o cargar su XML autorizado.'
                      : canWrite ? 'Revisa la clave y el XML autorizado de los comprobantes pendientes.'
                        : 'Tu acceso es de consulta. Un usuario con permiso de escritura puede gestionar los XML pendientes.'}
                  </p>
                  {recoveryMissingDocuments.length > 0 && <details className="tax-recovery-missing">
                    <summary>Ver {recoveryMissingDocuments.length} comprobante(s) pendientes</summary>
                    <ul>
                      {recoveryMissingDocuments.map(({ document, reason }) => (
                        <li key={document.id}>
                          <strong>{DOCUMENT_TYPE_LABELS[document.docType] ?? document.docType}</strong>
                          {' · '}{document.issueDate}
                          {' · '}{document.counterpartyName ?? document.counterpartyIdentification ?? 'Sin proveedor'}
                          {' · $'}{document.total}
                          {reason && <span> · {reason}</span>}
                        </li>
                      ))}
                    </ul>
                  </details>}
                </>
              ) : null}
              {xmlRecoveryQuery.data.status === 'COMPLETED' &&
              xmlRecoveryQuery.data.totalCount === 0 && blockedReceiverCount === 0 ? (
                <p className="fine-print">
                  No se hallaron claves válidas para consultar. Carga los XML o un ZIP desde el SRI.
                </p>
              ) : null}
            </div>
          ) : null}

          {(historicalCandidatesQuery.data ?? []).length > 0 ? (
            <ErpPanel title="Excepciones ATS · XML original faltante">
              <p className="fine-print">
                Solo para facturas reales autorizadas con RIDE verificado. La aprobación no crea un XML SRI,
                no reenvía la factura y no afecta Cartera.
              </p>
              <div className="tax-document-list">
                {historicalCandidatesQuery.data?.map((candidate) => (
                  <article className="tax-document-card" key={candidate.id}>
                    <header className="tax-document-header">
                      <div>
                        <span className="tax-document-direction">Emitido</span>
                        <h3>Factura · {candidate.issueDate}</h3>
                        <p>{candidate.customerName} · {candidate.documentNumber}</p>
                      </div>
                      <ErpStatusBadge tone={candidate.approved ? 'success' : 'warning'}>
                        {candidate.approved ? 'Aprobada para ATS' : 'XML original faltante'}
                      </ErpStatusBadge>
                    </header>
                    <dl className="tax-document-amounts">
                      <div><dt>Base</dt><dd>${candidate.subtotal}</dd></div>
                      <div><dt>IVA</dt><dd>${candidate.taxTotal}</dd></div>
                      <div className="tax-document-total"><dt>Total</dt><dd>${candidate.total}</dd></div>
                    </dl>
                    {!candidate.approved ? (
                      <div className="tax-exception-approval">
                        <label htmlFor={`exception-${candidate.id}`}>
                          Respaldo de transferencia bancaria
                        </label>
                        <input
                          id={`exception-${candidate.id}`}
                          value={exceptionEvidence[candidate.id] ?? ''}
                          placeholder="Ej.: estado bancario, fecha, referencia y valor neto"
                          onChange={(event) => setExceptionEvidence((current) => ({
                            ...current,
                            [candidate.id]: event.target.value,
                          }))}
                        />
                        <ErpButton
                          variant="primary"
                          disabled={approveHistoricalException.isPending || (exceptionEvidence[candidate.id]?.trim().length ?? 0) < 8}
                          onClick={() => confirmHistoricalException(candidate)}
                        >
                          Aprobar excepción IVA/ATS
                        </ErpButton>
                      </div>
                    ) : null}
                  </article>
                ))}
              </div>
              {approveHistoricalException.error ? (
                <p className="form-error" role="alert">{approveHistoricalException.error.message}</p>
              ) : null}
            </ErpPanel>
          ) : null}

          <div id="tax-month-form" className="tax-month-target" tabIndex={-1}>
          <ErpPanel
            title={`Formulario 104 · ${monthName(summary.month)} ${summary.year}`}
            actions={<>
              <ErpStatusBadge tone={summary.isPreliminary ? 'warning' : 'success'}>
                {summary.documentCount} comprobante(s)
              </ErpStatusBadge>
              <ErpButton
                variant="secondary"
                disabled={importIssued.isPending || !activePeriodId}
                onClick={() => activePeriodId && importIssued.mutate(activePeriodId)}
              >
                {importIssued.isPending ? 'Importando ventas…' : 'Importar mis ventas'}
              </ErpButton>
              <ErpButton
                variant="secondary"
                disabled={generateAts.isPending || !activePeriodId || summary.requiresExternalReview}
                onClick={() => activePeriodId && generateAts.mutate(activePeriodId)}
              >
                {generateAts.isPending ? 'Generando ATS…' : 'Generar ATS'}
              </ErpButton>
            </>}
          >
            <p className="fine-print">
              {summary.isPreliminary
                ? 'Valores parciales de control. Revisa los pendientes antes de copiar al formulario.'
                : 'Valores con punto decimal y dos decimales, listos para copiar al formulario.'}
            </p>
            <details className="tax-tools-disclosure tax-ats-disclosure">
              <summary>Ajustes del ATS</summary>
            <label className="form-field">
              Forma de pago para ventas sin dato en el XML
              <select value={atsPaymentMethod} disabled={generateAts.isPending}
                onChange={(event) => setAtsPaymentMethod(event.target.value)}>
                <option value="20">20 — Otros con sistema financiero (transferencia o depósito)</option>
                <option value="01">01 — Sin sistema financiero (efectivo)</option>
              </select>
              <small>Se usa 20 por defecto si falta la forma de pago. Puedes cambiarla a efectivo.
                Conserva los valores existentes y el XML autorizado.</small>
            </label>
            {foreignCustomers.length > 0 ? (
              <fieldset>
                <legend>Clientes extranjeros del ATS</legend>
                <p>Confirma el tipo de cada cliente. IAERP lo recordará para los otros meses.</p>
                {foreignCustomers.map(([id, name]) => (
                  <label className="form-field" key={id}>
                    Tipo de cliente extranjero · {name} · {id}
                    <select
                      value={foreignTypeFor(id)}
                      disabled={generateAts.isPending || atsCustomerTypesQuery.isPending}
                      onChange={(event) => setAtsForeignChoices((current) => ({
                        ...current, [id]: event.target.value,
                      }))}
                    >
                      <option value="">Selecciona el tipo</option>
                      <option value="01">Persona natural</option>
                      <option value="02">Empresa / sociedad</option>
                    </select>
                  </label>
                ))}
              </fieldset>
            ) : null}
            </details>
            {generateAts.error ? (
              <p className="form-error" role="alert">{generateAts.error.message}</p>
            ) : null}
            {updatePeriodStatus.error ? (
              <p className="form-error" role="alert">{updatePeriodStatus.error.message}</p>
            ) : null}
            {summary.requiresExternalReview && activePeriod?.status !== 'DECLARADO' ? (
              <div>
                <label className="form-field">
                  Acuse de la declaración de IVA presentada al SRI (PDF)
                  <input key={activePeriodId} type="file" accept="application/pdf,.pdf"
                    onChange={(event) => setFilingReceipt(event.target.files?.[0] ?? null)} />
                </label>
                <ErpButton variant="secondary" disabled={!filingReceipt || updatePeriodStatus.isPending}
                  onClick={() => filingReceipt && confirmPeriodStatus('DECLARADO', filingReceipt)}>
                  Registrar IVA presentado fuera de IAERP
                </ErpButton>
              </div>
            ) : null}
            {!summary.requiresExternalReview && activePeriod?.status === 'LISTO_REVISAR' ? (
              <ErpButton
                variant="primary"
                disabled={updatePeriodStatus.isPending}
                onClick={() => confirmPeriodStatus('LISTO_DECLARAR')}
              >
                Marcar listo para declarar
              </ErpButton>
            ) : null}
            {!summary.requiresExternalReview && activePeriod?.status === 'LISTO_DECLARAR' ? (
              <ErpButton
                variant="primary"
                disabled={updatePeriodStatus.isPending}
                onClick={() => confirmPeriodStatus('DECLARADO')}
              >
                Confirmar como declarado
              </ErpButton>
            ) : null}
            {generatedAnnex && !summary.requiresExternalReview ? (
              <div className="tax-ingest-result" role="status">
                <p>
                  ATS v{generatedAnnex.version} generado.{' '}
                  {generatedAnnex.downloadUrl ? (
                    <a href={generatedAnnex.downloadUrl}>Descargar ZIP</a>
                  ) : null}
                </p>
                {(issuesQuery.data ?? []).length > 0 ? (
                  <ul>
                    {issuesQuery.data?.map((issue) => (
                      <li key={issue.id}>
                        {issue.severity} {issue.lineNumber ? `línea ${issue.lineNumber}` : ''}: {issue.message} ({issue.status})
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="fine-print">Sin errores del SRI registrados todavía.</p>
                )}
              </div>
            ) : null}
            <ErpDataTable
          ariaLabel="Campos para copiar"
          rows={pasteFields}
          rowKey={(field) => field.fieldCode}
          columns={[
            { header: 'Campo', cell: (field) => (<><strong>{field.fieldCode}</strong></>) },
            { header: 'Concepto', cell: (field) => (<>{field.label}
                        {field.needsReview ? (
                          <small className="tax-review"> · revisar criterio tributario</small>
                        ) : null}</>) },
            { header: 'Valor', cell: (field) => (<>{field.value}</>) },
            { header: 'Respaldo', cell: (field) => (<>{field.documentCount} doc.</>) },
            { header: 'Acción', cell: (field) => (<><ErpButton
                          variant="ghost"
                          aria-label={`Copiar campo ${field.fieldCode}`}
                          disabled={summary.isPreliminary}
                          onClick={() => {
                            if (field.needsReview && !confirmReviewedValue(field.fieldCode)) return
                            void copyValue(field.fieldCode, field.value)
                          }}
                        >
                          {copiedField === field.fieldCode
                            ? 'Copiado'
                            : field.needsReview ? 'Revisar y copiar' : 'Copiar'}
                        </ErpButton></>) },
          ]}
        />

            {controlFields.length > 0 ? (
              <>
                <p className="tax-subhead">Solo control (el SRI los calcula)</p>
                <ErpDataTable
          ariaLabel="Campos de control"
          rows={controlFields}
          rowKey={(field) => field.fieldCode}
          columns={[
            { header: 'Campo', cell: (field) => (<>{field.fieldCode}</>) },
            { header: 'Concepto', cell: (field) => (<>{field.label}
                            {field.needsReview ? (
                              <small className="tax-review"> · revisar criterio tributario</small>
                            ) : null}</>) },
            { header: 'Valor', cell: (field) => (<>{field.value}</>) },
          ]}
        />
              </>
            ) : null}
          </ErpPanel>

          </div>
          <div id="tax-month-totals" className="tax-month-target" tabIndex={-1}>
          <ErpPanel title="Resumen del periodo">
            <dl className="tax-summary">
              <div><dt>Ventas brutas</dt><dd>${summary.amounts.ventasBrutas ?? '0.00'}</dd></div>
              <div><dt>IVA generado</dt><dd>${summary.amounts.ivaGenerado ?? '0.00'}</dd></div>
              <div><dt>Compras gravadas con IVA</dt><dd>${summary.amounts.comprasGravadasBase ?? '0.00'}</dd></div>
              <div><dt>Compras con tarifa 0 %</dt><dd>${summary.amounts.comprasTarifaCeroBase ?? '0.00'}</dd></div>
              <div><dt>Compras exentas de IVA</dt><dd>${summary.amounts.comprasExentasBase ?? '0.00'}</dd></div>
              <div><dt>Compras no objeto de IVA</dt><dd>${summary.amounts.comprasNoObjetoBase ?? '0.00'}</dd></div>
              <div><dt>Crédito tributario</dt><dd>${summary.amounts.ivaCreditoTributario ?? '0.00'}</dd></div>
              {summary.pendingPurchaseCount > 0 ? (
                <div className="tax-apart">
                  <dt>Compras pendientes de XML ({summary.pendingPurchaseCount})</dt>
                  <dd>${summary.pendingPurchaseTotal}</dd>
                </div>
              ) : null}
              <div><dt>Retenciones de IVA recibidas</dt><dd>${summary.amounts.retencionesIvaRecibidas ?? '0.00'}</dd></div>
              <div className="tax-apart">
                <dt>Retenciones de renta (no entran al IVA)</dt>
                <dd>${summary.amounts.retencionesRentaRecibidas ?? '0.00'}</dd>
              </div>
              {summary.amounts.retencionesIsdRecibidas !== undefined && (
                <div className="tax-apart">
                  <dt>Impuesto a la salida de divisas (ISD) retenido</dt>
                  <dd>${summary.amounts.retencionesIsdRecibidas}</dd>
                </div>
              )}
              {summary.amounts.retencionesIva100Efectuadas !== undefined && (
                <div><dt>IVA retenido como agente al 100 % · campo 731</dt>
                  <dd>${summary.amounts.retencionesIva100Efectuadas}</dd></div>
              )}
              <div className="tax-total">
                <dt>{hasCredit ? 'Crédito a favor por IVA propio' : 'Saldo a pagar por IVA propio'}</dt>
                <dd>{ivaBalance == null ? 'Sin dato' : `$${ivaBalance}`}</dd>
              </div>
            </dl>
          </ErpPanel>

          </div>
          <div id="tax-month-documents" className="tax-month-target" tabIndex={-1}>
          <ErpPanel title="Documentos usados" count={documentsQuery.data?.length}>
            {documentsQuery.isPending && <p aria-busy="true">Cargando respaldos…</p>}
            {documentsQuery.error && <p role="alert" className="form-error">No se pudieron consultar los respaldos. <ErpButton variant="ghost" onClick={() => void documentsQuery.refetch()}>Reintentar</ErpButton></p>}
            {(classificationsQuery.data ?? []).length ? <label className="tax-group-select">Agrupar por tag<select value={groupByClassificationId} onChange={(event) => setGroupByClassificationId(event.target.value)}><option value="">Tipo de comprobante</option>{classificationsQuery.data?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label> : null}
            <div className="tax-document-groups" aria-label="Documentos del periodo agrupados">
              {visibleDocumentGroups.filter((group) => group.items.length > 0).map((group) => (
                <details className="tax-document-group" key={group.key}>
                  <summary>
                    <span>
                      <strong>{group.title}</strong>
                      <small>{group.description}</small>
                    </span>
                    <span className="tax-document-group-metrics">
                      {group.items.length} doc. · ${group.key === 'purchases' ? formatCents(purchaseSuppliers.reduce((total, supplier) => total + supplier.cents, 0n)) : group.items.reduce((total, document) => total + Number(document.total), 0).toFixed(2)}
                    </span>
                  </summary>
                  <div className="tax-document-list">
                    {group.key === 'purchases' ? purchaseSuppliers.map(supplier => (
                      <details className="tax-document-group" key={supplier.key}>
                        <summary>
                          <span><strong>{supplier.name}</strong><small>{supplier.identification}</small></span>
                          <span className="tax-document-group-metrics">
                            {supplier.items.length} doc. · ${formatCents(supplier.cents)}
                            {supplier.preliminary > 0 && <small>{supplier.preliminary} preliminar(es)</small>}
                          </span>
                        </summary>
                        <div className="tax-document-list">{supplier.items.map(renderDocument)}</div>
                      </details>
                    )) : group.items.map(renderDocument)}
                  </div>
                </details>
              ))}
              {documentsQuery.isSuccess && documentsQuery.data.length === 0 ? (
                <ErpEmptyState
                  title="Sin comprobantes"
                  description="Carga los XML o el TXT del portal para este periodo."
                />
              ) : null}
            </div>
          </ErpPanel>
          </div>
        </>
      ) : null}
      </section>

      </div>
      <div role="tabpanel" id="tax-panel-retentions" aria-labelledby="tax-tab-retentions" hidden={tab !== 'retentions'}>
        <section id="tax-section-retentions" className="tax-onepage-section tax-retention-panel" aria-labelledby="tax-retentions-title">
          <h2 id="tax-retentions-title" className="tax-section-title">Retenciones</h2>
          <ErpPanel title="Retenciones y posible saldo a favor">
            {dashboardQuery.isPending ? <p className="fine-print">Revisando retenciones…</p> : null}
            {dashboardQuery.error ? <p className="form-error" role="alert">{dashboardQuery.error.message}</p> : null}
            {dashboardQuery.data?.annual ? (
              <>
                <ErpMetricGrid ariaLabel="Retenciones acumuladas">
                  <article className="metric-card"><span>Retenciones de renta registradas en el año</span><strong>{formatDashboardCurrency(dashboardQuery.data.annual.incomeTaxWithheld)}</strong></article>
                  <article className="metric-card"><span>Retenciones de IVA acumuladas</span><strong>{formatDashboardCurrency(dashboardQuery.data.annual.ivaWithheld)}</strong></article>
                  {dashboardQuery.data.annual.isdWithheld !== undefined && (
                    <article className="metric-card"><span>ISD retenido en el año</span><strong>{formatDashboardCurrency(dashboardQuery.data.annual.isdWithheld)}</strong></article>
                  )}
                </ErpMetricGrid>
                <div className="tax-refund-guidance" role="status">
                  <ErpStatusBadge tone={dashboardQuery.data.annual.refundStatus === 'REVIEW_AT_ANNUAL_CLOSE' ? 'warning' : 'neutral'}>
                    {dashboardQuery.data.annual.refundStatus === 'REVIEW_AT_ANNUAL_CLOSE' ? 'Revisar al cierre anual' : 'Sin crédito registrado'}
                  </ErpStatusBadge>
                  <p>{dashboardQuery.data.annual.refundMessage}</p>
                </div>
                {dashboardQuery.data.annual.preliminaryDocumentCount > 0 ? (
                  <p className="form-warning" role="alert">
                    Cálculo incompleto: {dashboardQuery.data.annual.preliminaryDocumentCount} comprobante(s)
                    preliminar(es) aún no tienen respaldo completo. Carga sus XML antes de evaluar un saldo a favor.
                  </p>
                ) : null}
                <div className="tax-refund-steps">
                  <article>
                    <strong>Renta</strong>
                    <p>Las retenciones son crédito contra el impuesto anual. Si exceden el impuesto causado, podría existir pago en exceso.</p>
                  </article>
                  <article>
                    <strong>IVA</strong>
                    <p>Se revisa por separado. La devolución depende de que el crédito por retenciones no pueda compensarse y de los respaldos exigidos.</p>
                  </article>
                </div>
              </>
            ) : null}
          </ErpPanel>
        </section>
      </div>
    </>
  )
}
