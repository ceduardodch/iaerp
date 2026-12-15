import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { FileText } from 'lucide-react'
import { useMutation, useQuery } from '@tanstack/react-query'

import { apiRequest, idempotencyKey, type TaxEvidence, type TenantContext } from '../../api'
import { ErpButton, ErpDataTable, ErpEmptyState, ErpFormPanel, ErpPanel, ErpStatusBadge } from '../erp'
import { ambiguousFiling, availableDocuments, casePath, documentRoles, readingField, save, type PdfReading, type CaseDetail, type DocumentEntry, type DisplayNames, type Filing } from './regulatory'

import { ReadingPanel } from './ReadingPanel'
import { OpenSourcePage } from './SourcePage'
import { LegacyMonth } from './LegacyMonth'
import { RenameButton, type StartRename } from './Rename'

type EditorProps = {
  token: string
  tenantId: string
  detail: CaseDetail
  onSave: () => void
  onRefresh?: () => Promise<void>
  onCancel: () => void
}

type UploadItem = {
  id: string; key: string; file: File; role: keyof typeof documentRoles;
  state: 'WAITING' | 'UPLOADING' | 'SAVED' | 'FAILED'; error?: string
}

function Attach({ token, tenantId, detail, onSave, onRefresh, onCancel, onAttached }: EditorProps & {
  onAttached: (docs: DocumentEntry[], complete: boolean) => void
}) {
  const existingKey = useRef<{ evidenceId: string; role: string; key: string } | null>(null)
  const [existing, setExisting] = useState(false)
  const [files, setFiles] = useState<UploadItem[]>([])
  const [uploading, setUploading] = useState(false)
  const [selectionError, setSelectionError] = useState('')
  const active = useRef(true)
  const controller = useRef<AbortController | null>(null)
  useLayoutEffect(() => {
    active.current = true; controller.current = new AbortController()
    return () => { active.current = false; controller.current?.abort() }
  }, [])
  const [announcement, setAnnouncement] = useState('')
  const evidence = useQuery({
    queryKey: ['regulatory', tenantId, 'existing-evidence', detail.taxPeriodId ?? null], enabled: existing,
    queryFn: ({ signal }) => apiRequest<TaxEvidence[]>(token, '/tax/evidence' +
      (detail.taxPeriodId ? '?tax_period_id=' + detail.taxPeriodId : ''), { signal }),
  })
  const mutation = useMutation({
    mutationFn: (form: FormData) => {
      const evidenceId = String(form.get('evidenceId')); const role = String(form.get('role'))
      if (existingKey.current?.evidenceId !== evidenceId || existingKey.current.role !== role) existingKey.current = { evidenceId, role, key: idempotencyKey('regulatory-document') }
      return save<DocumentEntry>(token, casePath + '/' + detail.id + '/documents', existingKey.current.key, form)
    }, onSuccess: async doc => { onAttached([doc], true); await onSave() },
  })
  const savedCount = files.filter(item => item.state === 'SAVED').length
  async function uploadFiles() {
    if (uploading) return
    setUploading(true)
    const queue = files.filter(item => item.state !== 'SAVED')
    const saved: DocumentEntry[] = []
    for (const item of queue) {
      if (!active.current) return
      setFiles(current => current.map(row => row.id === item.id ? { ...row, state: 'UPLOADING', error: undefined } : row))
      const form = new FormData(); form.set('role', item.role); form.set('file', item.file)
      try {
        const doc = await save<DocumentEntry>(token, casePath + '/' + detail.id + '/documents', item.key, form, controller.current?.signal)
        if (!active.current) return
        saved.push(doc)
        setFiles(current => current.map(row => row.id === item.id ? { ...row, state: 'SAVED' } : row))
      } catch (error) {
        if (!active.current) return
        setFiles(current => current.map(row => row.id === item.id ? { ...row, state: 'FAILED', error: error instanceof Error ? error.message : 'No se pudo guardar el archivo.' } : row))
      }
    }
    setUploading(false)
    const succeeded = saved.length
    if (succeeded) onAttached(saved, saved.length === queue.length)
    setAnnouncement(`${succeeded} ${succeeded === 1 ? 'archivo guardado' : 'archivos guardados'} en este intento. Los archivos ya guardados no se vuelven a enviar.`)
    if (succeeded) await onRefresh?.()
  }
  return <ErpFormPanel eyebrow={detail.obligation} title="Adjuntar documento" pending={uploading || mutation.isPending}
    error={mutation.error?.message} onCancel={onCancel}
    submitLabel={existing ? 'Guardar' : files.some(item => item.state === 'FAILED') ? 'Reintentar pendientes' : 'Guardar archivos'}
    submitDisabled={!existing && (!files.length || savedCount === files.length)}
    onSubmit={event => { event.preventDefault(); if (existing) mutation.mutate(new FormData(event.currentTarget)); else void uploadFiles() }}>
    <label>Origen<select disabled={uploading || savedCount > 0} value={existing ? 'existing' : 'file'} onChange={event => { setExisting(event.target.value === 'existing'); mutation.reset() }}>
      <option value="file">Archivos PDF</option><option value="existing">Evidencia de Tributario</option>
    </select></label>
    {existing ? <>
      <label>Tipo de documento<select name="role">{Object.entries(documentRoles).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
      <label>Evidencia de Tributario<select name="evidenceId" required defaultValue="">
        <option value="">{evidence.isPending ? 'Cargando documentos…' : 'Elegir PDF'}</option>
        {(evidence.data ?? []).filter(doc => doc.fileType === 'PDF').map(doc => <option key={doc.id} value={doc.id}>{doc.filename} · {doc.sha256.slice(0, 8)}</option>)}
      </select></label>
    </> : <>
      <label>Archivos PDF<input name="files" type="file" accept=".pdf,application/pdf" multiple required={!files.length} disabled={uploading || savedCount > 0}
        onChange={event => {
          const chosen = Array.from(event.target.files ?? [])
          const invalid = chosen.length > 20 ? 'Selecciona hasta 20 PDF por carga.' : chosen.some(file => file.size > 10 * 1024 * 1024) ? 'Cada PDF debe pesar hasta 10 MB.' : chosen.reduce((sum, file) => sum + file.size, 0) > 50 * 1024 * 1024 ? 'La carga completa debe pesar hasta 50 MB.' : ''
          setSelectionError(invalid); setAnnouncement('')
          setFiles(invalid ? [] : chosen.map(file => ({ id: crypto.randomUUID(), key: idempotencyKey('regulatory-document'), file, role: 'DECLARATION', state: 'WAITING' })))
          if (invalid) event.currentTarget.value = ''
        }} /></label>
      <p className="fine-print">Hasta 20 PDF, 10 MB por archivo y 50 MB por carga. Elige el tipo de cada archivo antes de guardar. Los archivos guardados se conservan al salir.</p>
      {selectionError && <p className="form-error" role="alert">{selectionError}</p>}
      {files.length > 0 && <><progress max={files.length} value={savedCount} aria-label="Archivos guardados" /><p>{savedCount} de {files.length} archivos guardados</p></>}
      <ul className="regulatory-upload-list">{files.map(item => <li key={item.id}>
        <strong>{item.file.name}</strong>
        <label htmlFor={`upload-role-${item.id}`}>Tipo de documento para {item.file.name}</label><select id={`upload-role-${item.id}`} disabled={uploading || item.state !== 'WAITING'} value={item.role}
          onChange={event => setFiles(current => current.map(row => row.id === item.id ? { ...row, role: event.target.value as UploadItem['role'] } : row))}>
          {Object.entries(documentRoles).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        {item.state === 'UPLOADING' && <progress aria-label={'Cargando ' + item.file.name} />}
        <span>{item.state === 'SAVED' ? 'Guardado' : item.state === 'FAILED' ? 'No guardado' : item.state === 'UPLOADING' ? 'Guardando…' : 'Pendiente'}</span>
        {item.error && <p className="form-error" role="alert">{item.error}</p>}
      </li>)}</ul>
      {savedCount > 0 && !uploading && <ErpButton onClick={onSave}>Volver a documentos</ErpButton>}
    </>}
    <p role="status">{announcement}</p>
    {existing && evidence.error && <p role="alert">{evidence.error.message}</p>}
  </ErpFormPanel>
}

function Download({ token, caseId, document, name }: { token: string; caseId: string; document: DocumentEntry; name: string }) {
  const download = useMutation({
    mutationFn: () => apiRequest<{ url: string }>(token, casePath + '/' + caseId + '/documents/' + document.id + '/download'),
    onSuccess: result => {
      const link = window.document.createElement('a')
      link.href = result.url
      link.rel = 'noopener noreferrer'
      link.download = /\.pdf$/i.test(name) ? name : name + '.pdf'
      link.click()
    },
  })
  return <><ErpButton variant="ghost" disabled={download.isPending}
    aria-label={'Descargar ' + name} onClick={() => download.mutate()}>Descargar</ErpButton>
    {download.error && <small role="alert">{download.error.message}</small>}</>
}

function documentOptions(documents: DocumentEntry[], role: DocumentEntry['role'], names: DisplayNames) {
  return documents.filter(doc => doc.role === role).map(doc => <option key={doc.id} value={doc.id}>{names.document(doc)}</option>)
}

function FilingPage({ token, caseId, draft, index }: { token: string; caseId: string; draft?: PdfReading; index: number }) {
  const [page, setPage] = useState(String(draft?.amounts[index]?.page ?? ''))
  return <>
    <label>Página de la declaración<input type="number" min={1} max={draft?.pageCount || 1000} step={1}
      name={'page' + index} value={page} onChange={event => setPage(event.target.value)} required /></label>
    {draft && Number.isInteger(Number(page)) && Number(page) >= 1 && Number(page) <= draft.pageCount &&
      <OpenSourcePage token={token} caseId={caseId} documentId={draft.documentId} page={Number(page)} />}
  </>
}

function RegisterFiling({ token, detail, active, names, draft, onSave, onCancel }: EditorProps & {
  active?: Filing; names: DisplayNames; draft?: PdfReading
}) {
  const [previous] = useState(active)
  const [key] = useState(() => idempotencyKey('regulatory-filing'))
  const [amountRows, setAmountRows] = useState<number[]>(() => draft?.amounts.map((_, i) => i) ?? [])
  const [nextIndex, setNextIndex] = useState(draft?.amounts.length ?? 0)
  const declarations = availableDocuments(detail, 'DECLARATION')
  const receipts = availableDocuments(detail, 'RECEIPT')
  const monthly = !detail.taxPeriodId && detail.authority === 'SRI' && detail.obligation.trim().toUpperCase() === 'IVA'
    && !/\b(?:semest|trimest|anual|ejercicio)/i.test(detail.periodLabel)
  const monthLabels = Array.from({ length: 12 }, (_, i) => new Intl.DateTimeFormat('es-EC', {
    month: 'long', timeZone: 'UTC',
  }).format(new Date(Date.UTC(2000, i, 1))))
  const reported = readingField(draft, 'period')
  const initialMonth = (reported ?? detail.periodLabel).match(new RegExp('^' + detail.year + '-(0[1-9]|1[0-2])$'))
  const calendarMonth = monthLabels.findIndex(m => detail.periodLabel.toLocaleLowerCase('es').split(/[^a-záéíóúñ]+/).includes(m))
  const mutation = useMutation({
    mutationFn: (form: FormData) => save(token, casePath + '/' + detail.id + '/filings', key, {
      reference: form.get('reference'), filedOn: form.get('filedOn'), subjectRuc: form.get('subjectRuc'),
      declarationDocumentId: form.get('declarationDocumentId'), receiptDocumentId: form.get('receiptDocumentId'),
      supersedesId: previous?.id ?? null, reason: previous ? form.get('reason') : null,
      ...(monthly ? { fiscalMonth: Number(form.get('fiscalMonth')) } : {}),
      amounts: amountRows.map(i => ({
        code: form.get('code' + i), label: form.get('label' + i), amount: form.get('amount' + i), page: Number(form.get('page' + i)),
      })),
    }),
    onSuccess: onSave,
  })
  return <ErpFormPanel title={previous ? 'Registrar sustitutiva' : 'Registrar presentación'} eyebrow={detail.obligation}
    pending={mutation.isPending} error={mutation.error?.message} onCancel={onCancel}
    submitLabel={previous ? 'Confirmar sustitutiva' : 'Confirmar presentación'}
    onSubmit={e => { e.preventDefault(); mutation.mutate(new FormData(e.currentTarget)) }}>
    {draft && <p>Revisa los casilleros y sus páginas antes de confirmar los valores que podrá consultar Grok.</p>}
    {previous && <p>La versión {previous.version} seguirá vigente hasta que confirmes esta sustitutiva.</p>}
    {monthly && <label>Mes fiscal<select name="fiscalMonth" required defaultValue={initialMonth ? String(Number(initialMonth[1])) : calendarMonth >= 0 ? String(calendarMonth + 1) : ''}>
      <option value="">Elegir mes</option>{monthLabels.map((label, i) => <option key={label} value={i + 1}>{label}</option>)}
    </select></label>}
    <label>Referencia oficial<input name="reference" defaultValue={readingField(draft, 'reference')} required /></label>
    <label>Fecha de presentación<input type="date" name="filedOn" defaultValue={readingField(draft, 'filedOn')} required /></label>
    <label>RUC que consta en el formulario<input name="subjectRuc" defaultValue={readingField(draft, 'ruc')} inputMode="numeric" pattern="[0-9]{13}" maxLength={13} required /></label>
    <label>Declaración presentada<select name="declarationDocumentId" defaultValue={draft?.documentId ?? ''} required>
      <option value="" disabled>Elegir declaración</option>{documentOptions(draft ? declarations.filter(doc => doc.id === draft.documentId) : declarations, 'DECLARATION', names)}
    </select></label>
    <label>Acuse de presentación<select name="receiptDocumentId" defaultValue={receipts.length === 1 ? receipts[0]?.id : ''} required>
      <option value="" disabled>Elegir acuse</option>{documentOptions(receipts, 'RECEIPT', names)}
    </select></label>
    {previous && <label>Motivo de la sustitución<input name="reason" required /></label>}
    <fieldset className="regulatory-fields"><legend>Casilleros verificados</legend>
      {amountRows.map((i, index) => <fieldset key={i} className="regulatory-fields">
        <legend>Casillero {index + 1}</legend>
        <label>Código<input name={'code' + i} defaultValue={draft?.amounts[i]?.code} required /></label>
        <label>Nombre del casillero<input name={'label' + i} defaultValue={draft?.amounts[i]?.label} required /></label>
        <label>Importe USD<input type="number" step="0.01" name={'amount' + i} defaultValue={draft?.amounts[i]?.amount} required /></label>
        <FilingPage token={token} caseId={detail.id} draft={draft} index={i} />
        <ErpButton onClick={() => setAmountRows(rows => rows.filter(id => id !== i))}>Quitar casillero</ErpButton>
      </fieldset>)}
      <ErpButton onClick={() => { setAmountRows([...amountRows, nextIndex]); setNextIndex(nextIndex + 1) }}>Añadir casillero</ErpButton>
    </fieldset>
  </ErpFormPanel>
}

export function CaseContents({ token, context, detail: storedDetail, names, rename, onSaved }: {
  token: string; context: TenantContext; detail: CaseDetail; names: DisplayNames; rename?: StartRename; onSaved: () => Promise<void>
}) {
  const [editor, setEditor] = useState<'document' | 'filing' | null>(null)
  const [documentsToRead, setDocumentsToRead] = useState<DocumentEntry[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [draft, setDraft] = useState<PdfReading>()
  const [batchComplete, setBatchComplete] = useState(true)
  const [checks, setChecks] = useState<Record<string, Pick<DocumentEntry, 'identityStatus' | 'confirmationBlocked'>>>({})
  const onRead = useCallback((reading: PdfReading) => {
    const confirmationBlocked = reading.periodMismatch || ambiguousFiling(reading)
    setChecks(previous => {
      const existing = previous[reading.documentId]
      if (existing?.identityStatus === reading.identityStatus && existing.confirmationBlocked === confirmationBlocked) return previous
      return { ...previous, [reading.documentId]: { identityStatus: reading.identityStatus, confirmationBlocked } }
    })
  }, [])
  const detail = { ...storedDetail, documents: storedDetail.documents.map(doc => ({ ...doc, ...checks[doc.id] })) }
  const selected = documentsToRead.find(doc => doc.id === selectedId)
  function openDocument(doc: DocumentEntry) {
    setDocumentsToRead([doc])
    setSelectedId(doc.id)
  }
  function attached(docs: DocumentEntry[], complete: boolean) {
    setDocumentsToRead(prior => [...new Map([...prior, ...docs].map(doc => [doc.id, doc])).values()])
    setSelectedId(prior => prior || docs[0]?.id || '')
    setBatchComplete(complete)
  }
  const canWrite = context.scopes.includes('tax:write')
  const canConfirm = canWrite && context.roles.some(role => ['owner', 'admin', 'accountant'].includes(role))
  const filings = [...detail.filings].sort((a,b) => b.version - a.version)
  const missing = (['DECLARATION', 'RECEIPT'] as const).filter(role => !detail.documents.some(d => d.role === role && d.identityStatus === 'MATCHED'))
  const editorProps = { onRefresh: onSaved, token, tenantId: context.tenantId, detail, onCancel: () => setEditor(null), onSave: async () => { await onSaved(); setEditor(null) } }
  const sheet = selected && <div className="regulatory-reader">
    {documentsToRead.length > 1 && <div>
      <label htmlFor="regulatory-reading-document">Documento de la ficha</label>
      <select id="regulatory-reading-document" value={selectedId} onChange={e => setSelectedId(e.target.value)}>
        {documentsToRead.map(doc => <option key={doc.id} value={doc.id}>{names.document(doc)}</option>)}
      </select>
    </div>}
    <ReadingPanel token={token} tenantId={context.tenantId} detail={detail} document={selected} name={names.document(selected)}
      canConfirm={canConfirm && (editor !== 'document' || batchComplete)} onRead={onRead}
      onReview={reading => { setDraft(reading); setEditor('filing') }} />
  </div>
  if (editor === 'document') return <><Attach {...editorProps} onAttached={attached} />{sheet}</>
  if (editor === 'filing') return <RegisterFiling {...editorProps} active={filings[0]} names={names} draft={draft} />
  return <>
    <ErpPanel title="Documentos" count={detail.documents.length}
      actions={canWrite && <ErpButton onClick={() => { setDocumentsToRead([]); setSelectedId(''); setBatchComplete(false); setEditor('document') }}>Adjuntar documento</ErpButton>}>
      {missing.length > 0 && <p>Respaldo pendiente de verificar: {missing.map(r => documentRoles[r]).join(' y ')}.</p>}
      <ErpDataTable rows={detail.documents} rowKey={doc => doc.id} ariaLabel="Documentos del expediente"
        columns={[
          { header: 'Documento', cell: doc => <span className="regulatory-file-name"><span className="regulatory-pdf-icon"><FileText size={23} aria-hidden="true" /></span>
            <span>{names.document(doc)}{names.document(doc) !== doc.filename && <small>Original: {doc.filename}</small>}</span></span> },
          { header: 'Tipo', cell: doc => documentRoles[doc.role] },
          { header: 'RUC del documento', cell: doc => ({ MATCHED: 'Coincide', MISMATCH: 'Otra empresa', UNREADABLE: 'Revisión pendiente' })[doc.identityStatus] },
          { header: 'Archivo', cell: doc => <span className="regulatory-file-actions">
            <ErpButton variant="ghost" aria-label={'Leer documento ' + names.document(doc)} onClick={() => openDocument(doc)}>Leer documento</ErpButton>
            <Download token={token} caseId={detail.id} document={doc} name={names.document(doc)} />
            {rename && <RenameButton name={names.document(doc)} onClick={() => rename({ target: { kind: 'document', id: doc.id }, current: names.document(doc) })} />}</span> },
        ]} emptyState={<ErpEmptyState title="Sin documentos" description="Adjunta la declaración y su acuse para respaldar una presentación." />} />
    </ErpPanel>
    {sheet}
    {canConfirm && detail.filings.length > 0 && !detail.taxPeriodId && detail.authority === 'SRI'
      && detail.obligation.trim().toUpperCase() === 'IVA' && !/\b(?:semest|trimest|anual|ejercicio)/i.test(detail.periodLabel)
      && <LegacyMonth token={token} detail={detail} onSaved={onSaved} />}
    <ErpPanel title="Presentaciones" count={filings.length}
      actions={canConfirm && <ErpButton disabled={!!missing.length || !availableDocuments(detail, 'DECLARATION').length || !availableDocuments(detail, 'RECEIPT').length}
        onClick={() => { setDraft(undefined); setEditor('filing') }}>{filings.length ? 'Registrar sustitutiva' : 'Registrar presentación'}</ErpButton>}>
      {!filings.length && <ErpEmptyState title="Presentación pendiente" description="Todavía no se ha confirmado una presentación para este expediente." />}
      {filings.map((item, index) => {
        const declaration = detail.documents.find(d => d.id === item.declarationDocumentId)
        const receipt = detail.documents.find(d => d.id === item.receiptDocumentId)
        return <article className="regulatory-filing" id={'regulatory-filing-' + item.id} key={item.id}>
          <h3>Versión {item.version} <ErpStatusBadge tone={index === 0 ? 'success' : 'neutral'}>{index === 0 ? 'Vigente' : 'Sustituida'}</ErpStatusBadge></h3>
          <p>{item.reference} · {item.filedOn}</p>
          {item.reason && <p>Motivo: {item.reason}</p>}
          {declaration && <p>Declaración: {names.document(declaration)} <Download token={token} caseId={detail.id} document={declaration} name={names.document(declaration)} /></p>}
          {receipt && <p>Acuse: {names.document(receipt)} <Download token={token} caseId={detail.id} document={receipt} name={names.document(receipt)} /></p>}
          {item.amounts.length ? <ErpDataTable ariaLabel={'Valores declarados en versión ' + item.version} rows={item.amounts} rowKey={a => a.code}
            columns={[{ header: 'Casillero', cell: a => a.code + ' · ' + a.label },
              { header: 'USD', cell: a => a.amount }, { header: 'Página', cell: a => <OpenSourcePage token={token} caseId={detail.id} documentId={item.declarationDocumentId} page={a.page} /> }]} /> : <p>Sin importes verificados.</p>}
        </article>
      })}
    </ErpPanel>
  </>
}
