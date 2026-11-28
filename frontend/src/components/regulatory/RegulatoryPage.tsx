import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Folder } from 'lucide-react'

import { ApiError, apiRequest, idempotencyKey, type TaxPeriod, type TenantContext } from '../../api'
import { ErpButton, ErpDataTable, ErpEmptyState, ErpFormPanel, ErpPageHeader, ErpPanel, ErpStatusBadge, ErpToolbar } from '../erp'
import { CaseContents } from './CaseContents'
import { authorityLabels, casePath, listCases, save, type Authority, type CaseDetail, type CaseEntry } from './regulatory'
import { linkedRegulatoryCase, replaceRegulatoryLink } from '../../utils/regulatoryLink'
import './regulatory.css'

const folderPath = (row: CaseEntry): string[] => [
  authorityLabels[row.authority],
  ...(row.jurisdiction ? [row.jurisdiction] : []),
  row.obligation,
  String(row.year),
]

function NewCase({ token, context, onSaved, onCancel }: {
  token: string; context: TenantContext; onSaved: (id: string) => void; onCancel: () => void
}) {
  const [key] = useState(() => idempotencyKey('regulatory-case'))
  const [authority, setAuthority] = useState<Authority>('SRI')
  const [obligation, setObligation] = useState('')
  const [year, setYear] = useState(String(new Date().getFullYear()))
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
    {authority === 'MUNICIPIO' && <label>Cantón<input name="jurisdiction" maxLength={120} required /></label>}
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

function Explorer({ rows, company, open }: { rows: CaseEntry[]; company: string; open: (id: string) => void }) {
  const [path, setPath] = useState<string[]>([])
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const term = search.trim().toLocaleLowerCase('es')
  const visible = rows.filter(row => {
    const parts = folderPath(row)
    return path.every((part, i) => parts[i] === part)
      && (!status || row.status === status)
      && [...parts, row.periodLabel, row.authority].join(' ').toLocaleLowerCase('es').includes(term)
  })
  const filtered = Boolean(term || status)
  const folders = new Set<string>()
  const items = visible.filter(row => {
    const next = folderPath(row)[path.length]
    if (!filtered && next) {
      folders.add(next)
      return false
    }
    return true
  })
  return <>
    <ErpToolbar>
      <label className="search-field">Buscar expediente<input type="search" value={search}
        placeholder="Organismo, trámite o período" onChange={e => setSearch(e.target.value)} /></label>
      <label className="search-field">Estado<select value={status} onChange={e => setStatus(e.target.value)}>
        <option value="">Todos</option><option value="PENDING">Pendiente</option><option value="FILED">Presentado</option>
      </select></label>
    </ErpToolbar>
    <nav aria-label="Ruta de carpetas" className="regulatory-path">
      {[company, ...path].map((name, i) => <span key={i}>{i > 0 && ' / '}
        {i === path.length ? <strong>{name}</strong> :
          <ErpButton variant="ghost" onClick={() => setPath(path.slice(0, i))}>{name}</ErpButton>}
      </span>)}
    </nav>
    {folders.size > 0 && <ErpPanel title="Carpetas">
      <div className="regulatory-folders">{[...folders].sort((a,b) => a.localeCompare(b,'es')).map(name =>
        <ErpButton key={name} onClick={() => setPath([...path, name])}>
          <Folder size={18} aria-hidden="true" /> {name}
        </ErpButton>)}</div>
    </ErpPanel>}
    {(items.length > 0 || !folders.size) && <ErpPanel title="Expedientes" count={items.length}>
      <ErpDataTable ariaLabel="Expedientes regulatorios" rows={items} rowKey={r => r.id}
        columns={[
          { header: 'Obligación', cell: r => <ErpButton variant="ghost" onClick={() => open(r.id)}>{r.obligation}</ErpButton> },
          { header: 'Organismo', cell: r => [authorityLabels[r.authority], r.jurisdiction].filter(Boolean).join(' · ') },
          { header: 'Período', cell: r => r.periodLabel + ' · ' + r.year },
          { header: 'Estado', cell: r => <ErpStatusBadge tone={r.status === 'FILED' ? 'success' : 'warning'}>{r.status === 'FILED' ? 'Presentado' : 'Pendiente'}</ErpStatusBadge> },
        ]}
        emptyState={<ErpEmptyState title="Sin expedientes" description={filtered ? 'Revisa los filtros de esta carpeta.' : 'Aún no se han registrado expedientes en esta carpeta.'} />} />
    </ErpPanel>}
  </>
}

export default function RegulatoryPage({ token, context }: { token: string; context: TenantContext }) {
  const cache = useQueryClient()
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
  if (creating) return <NewCase token={token} context={context} onCancel={() => setCreating(false)}
    onSaved={id => { setCreating(false); setSelected(id); void refresh() }} />
  const query = selected ? detail : list
  return <div className="regulatory-page">
    <ErpPageHeader eyebrow={context.name} title={detail.data && selected ? detail.data.obligation : 'Expedientes regulatorios'}
      subtitle={detail.data && selected ? [...folderPath(detail.data), detail.data.periodLabel].join(' / ') : undefined}
      actions={selected ? <ErpButton onClick={() => setSelected('')}>Volver a expedientes</ErpButton> :
        canWrite && <ErpButton variant="primary" onClick={() => setCreating(true)}>Nuevo expediente</ErpButton>} />
    {unavailable && <p role="status">El expediente solicitado no está disponible para esta empresa.</p>}
    {query.isPending && <p role="status">Cargando expedientes…</p>}
    {query.isError && <p className="form-error" role="alert">{query.error.message} <ErpButton onClick={() => void query.refetch()}>Reintentar</ErpButton></p>}
    {selected && detail.data && <CaseContents key={selected} token={token} context={context} detail={detail.data} onSaved={refresh} />}
    {!selected && list.data && <Explorer rows={list.data} company={context.name} open={setSelected} />}
  </div>
}
