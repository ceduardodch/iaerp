import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Plus } from 'lucide-react'

import { ApiError, apiRequest, idempotencyKey, type TaxPeriod, type TenantContext } from '../../api'
import { ErpButton, ErpEmptyState, ErpFormPanel, ErpPageHeader } from '../erp'
import { CaseContents } from './CaseContents'
import { authorityLabels, casePath, listCases, save, displayNames, folderPath, updateName, type NameIndex, type Authority, type CaseDetail, type CaseEntry } from './regulatory'
import { linkedRegulatoryCase, replaceRegulatoryLink } from '../../utils/regulatoryLink'
import { Explorer, FolderTrail } from './Explorer'
import { RenameButton, RenameDialog, type RenameItem } from './Rename'
import { DeleteFolderDialog, type DeleteItem } from './DeleteFolder'
import { fiscalYear } from '../../utils/annualDocuments'
import './regulatory.css'

function NewCase({ token, context, path, folderCase, onSaved, onCancel }: {
  token: string; context: TenantContext; path: string[]; folderCase?: CaseEntry; onSaved: (id: string) => void; onCancel: () => void
}) {
  const [key] = useState(() => idempotencyKey('regulatory-case'))
  const [authority, setAuthority] = useState<Authority>((path[0] as Authority) ?? 'SRI')
  const obligationDepth = folderCase?.jurisdiction ? 3 : 2
  const [obligation, setObligation] = useState(path.length >= obligationDepth ? folderCase?.obligation ?? '' : '')
  const [year, setYear] = useState(String(path.length > obligationDepth && folderCase ? folderCase.year : fiscalYear()))
  const [periodId, setPeriodId] = useState('')
  const [manualLabel, setManualLabel] = useState('')
  const isIva = authority === 'SRI' && obligation.trim().toUpperCase() === 'IVA'
  const periods = useQuery({
    queryKey: ['regulatory', context.tenantId, 'iva-periods', year],
    enabled: isIva && /^\d{4}$/.test(year),
    queryFn: ({ signal }) => apiRequest<TaxPeriod[]>(token, '/tax/periods?obligation_type=IVA&year=' + year, { signal }),
  })
  const linkedPeriod = isIva ? periods.data?.find(p => p.id === periodId) : undefined
  const periodLabel = linkedPeriod ? linkedPeriod.year + '-' + String(linkedPeriod.month).padStart(2, '0') : manualLabel
  const mutation = useMutation({
    mutationFn: (data: FormData) => save<CaseEntry>(token, casePath, key, {
      authority, obligation: obligation.trim(), year: Number(year),
      ...(linkedPeriod ? { taxPeriodId: linkedPeriod.id } : {}),
      periodLabel: String(data.get('periodLabel')).trim(), jurisdiction: data.get('jurisdiction') || null,
    }),
    onSuccess: (entry) => onSaved(entry.id),
  })
  return <ErpFormPanel title="Nuevo expediente" eyebrow={context.name} pending={mutation.isPending}
    error={mutation.error?.message} onCancel={onCancel}
    onSubmit={(event) => { event.preventDefault(); mutation.mutate(new FormData(event.currentTarget)) }}>
    <label>Organismo<select value={authority} onChange={e => setAuthority(e.target.value as Authority)}>
      {Object.entries(authorityLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
    </select></label>
    {authority === 'MUNICIPIO' && <label>Cantón<input name="jurisdiction" defaultValue={path[0] === 'MUNICIPIO' ? path[1] : undefined} maxLength={120} required /></label>}
    <label>Obligación o trámite<input name="obligation" maxLength={160} value={obligation} onChange={e => setObligation(e.target.value)} required /></label>
    <label>Ejercicio<input name="year" type="number" required min={1900} max={2100} value={year} onChange={e => setYear(e.target.value)} /></label>
    {isIva && <label>Mes de Tributario vinculado<select key={year} name="taxPeriodId" value={linkedPeriod?.id ?? ''} onChange={e => setPeriodId(e.target.value)}>
      <option value="">Sin vincular</option>{(periods.data ?? []).map(p =>
        <option key={p.id} value={p.id}>{p.year}-{String(p.month).padStart(2, '0')}</option>)}
    </select></label>}
    {isIva && periods.error && <p role="alert">{periods.error.message}</p>}
    <label>Período o referencia<input name="periodLabel" readOnly={!!linkedPeriod} value={periodLabel} onChange={e => setManualLabel(e.target.value)} maxLength={100} required placeholder="Ej. Octubre o ejercicio anual" /></label>
  </ErpFormPanel>
}

export default function RegulatoryPage({ token, context }: { token: string; context: TenantContext }) {
  const cache = useQueryClient()
  const [path, setPath] = useState<string[]>([])
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [deleting, setDeleting] = useState<DeleteItem | null>(null)
  const [renaming, setRenaming] = useState<RenameItem | null>(null)
  const [announcement, setAnnouncement] = useState('')
  const [selected, select] = useState(linkedRegulatoryCase)
  function setSelected(id: string) {
    setUnavailable(false)
    replaceRegulatoryLink(id)
    select(id)
  }
  const [unavailable, setUnavailable] = useState(false)
  const [creating, setCreating] = useState(false)
  const canRead = context.scopes.includes('tax:read')
  const canWrite = context.scopes.includes('tax:write')
  const base = ['regulatory', context.tenantId]
  const aliases = useQuery({ queryKey: [...base, 'names'], enabled: canRead,
    queryFn: ({ signal }) => apiRequest<NameIndex>(token, '/regulatory/names', { signal }) })
  const names = useMemo(() => displayNames(aliases.data), [aliases.data])
  const rename = canWrite && aliases.isSuccess ? setRenaming : undefined
  function navigate(next: string[]) {
    setPath(next)
    setSearch('')
    setStatus('')
    setSelected('')
  }
  const list = useQuery({ queryKey: [...base, 'list'], enabled: canRead && !selected && !creating,
    queryFn: ({ signal }) => listCases(token, signal) })
  const detail = useQuery({ queryKey: [...base, 'case', selected], enabled: canRead && !!selected,
    retry: (count, error) => !(error instanceof ApiError && [403, 404].includes(error.status)) && count < 2,
    queryFn: ({ signal }) => apiRequest<CaseDetail>(token, casePath + '/' + selected, { signal }) })
  useEffect(() => {
    if (selected && detail.error instanceof ApiError && [403, 404].includes(detail.error.status)) {
      replaceRegulatoryLink('')
      select('')
      setUnavailable(true)
    }
  }, [selected, detail.error])
  const refresh = () => cache.invalidateQueries({ queryKey: base })
  if (!canRead) return <ErpEmptyState title="Expedientes regulatorios" description="Necesitas el permiso de lectura tributaria para consultar esta empresa." />
  if (creating) return <NewCase path={path} folderCase={list.data?.find(row => {
    const parts = folderPath(row)
    return path.length > 0 && path.every((key, i) => parts[i] === key)
  })} token={token} context={context} onCancel={() => setCreating(false)}
    onSaved={id => { setCreating(false); setSelected(id); void refresh() }} />
  const query = selected ? detail : list
  const current = selected ? detail.data : undefined
  return <div className="regulatory-page">
    <ErpPageHeader eyebrow={context.name} title={current ? names.case(current) : 'Expedientes regulatorios'}
      subtitle={current ? current.obligation + ' · ' + current.periodLabel : undefined}
      actions={selected ? <>
        {current && rename && <RenameButton name={names.case(current)} onClick={() => rename({
          target: { kind: 'case', id: current.id }, current: names.case(current),
        })} />}
        {current && canWrite && <ErpButton variant="danger" onClick={() => setDeleting({ target: { kind: 'case', id: current.id }, name: names.case(current), count: 1, pathLabel: [...folderPath(current).map((_, i) => names.folder(folderPath(current).slice(0, i + 1))), names.case(current)].join(' / '), parentPath: folderPath(current) })}>Borrar expediente</ErpButton>}
        <ErpButton onClick={() => setSelected('')}><ArrowLeft size={16} aria-hidden="true" />Volver a expedientes</ErpButton>
      </> : canWrite && <ErpButton variant="primary" onClick={() => setCreating(true)}><Plus size={16} aria-hidden="true" />Nuevo expediente</ErpButton>} />
    <FolderTrail company={context.name} names={names} path={current ? folderPath(current) : path}
      current={current ? names.case(current) : undefined} navigate={navigate} />
    {unavailable && <p role="status">El expediente solicitado no está disponible para esta empresa.</p>}
    {aliases.isError && <p className="form-error" role="alert">No se pudieron cargar los nombres personalizados.
      {' '}<ErpButton onClick={() => void aliases.refetch()}>Reintentar nombres</ErpButton></p>}
    {query.isPending && <p role="status">Cargando expedientes…</p>}
    {query.isError && <p className="form-error" role="alert">{query.error.message} <ErpButton onClick={() => void query.refetch()}>Reintentar</ErpButton></p>}
    {current && <CaseContents key={current.id} token={token} context={context} detail={current} names={names} rename={rename} onSaved={refresh} />}
    {!selected && list.data && <Explorer rows={list.data} path={path} names={names} rename={rename} navigate={navigate}
      remove={canWrite ? setDeleting : undefined} search={search} setSearch={setSearch} status={status} setStatus={setStatus} open={setSelected} />}
    {deleting && canWrite && <DeleteFolderDialog item={deleting} token={token} onClose={() => setDeleting(null)} onDeleted={async () => {
      navigate(deleting.parentPath)
      setAnnouncement('Carpeta o expediente vacío eliminado.')
      await refresh()
    }} />}
    <span className="regulatory-announcement" role="status">{announcement}</span>
    {renaming && rename && <RenameDialog item={renaming} token={token} onClose={() => setRenaming(null)}
      onSaved={name => {
        cache.setQueryData<NameIndex>([...base, 'names'], index => index && updateName(index, renaming.target, name))
        void cache.invalidateQueries({ queryKey: [...base, 'names'] })
        setAnnouncement('Nombre actualizado.')
      }} />}
  </div>
}
