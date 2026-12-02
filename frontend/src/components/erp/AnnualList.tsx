import { useEffect, useState, type PropsWithChildren, type ReactNode } from 'react'
import { useInfiniteQuery } from '@tanstack/react-query'
import { ErpButton } from './index'
import { currencyLabel, fiscalYear, monthLabel } from '../../utils/annualDocuments'
import { ChevronRight } from 'lucide-react'
import { fetchAnnualDocumentMonthPage, type AnnualDocumentOverview, type AnnualDocumentMonth } from '../../api'

export function AnnualYearSelect({ year, years = [], onChange, label = 'Año' }: {
  year: number; years?: number[]; onChange: (year: number) => void; label?: string
}) {
  const suggested = [...new Set([fiscalYear(), year, ...years])].sort((a, b) => b - a)
  const others = Array.from({ length: 101 }, (_, index) => 2100 - index).filter((item) => !suggested.includes(item))
  return <label className="search-field annual-year-select"><span>{label}</span><select value={year} onChange={(event) => onChange(Number(event.target.value))}>
    <optgroup label="Años disponibles">{suggested.map((item) => <option key={item} value={item}>{item}{item === fiscalYear() ? ' · actual' : ''}</option>)}</optgroup>
    <optgroup label="Otros años">{others.map((item) => <option key={item} value={item}>{item}</option>)}</optgroup>
  </select></label>
}

export function AnnualTotal({ label, year, data, error, pending, filtered = false }: {
  label: string; year: number; data?: AnnualDocumentOverview; error?: Error | null; pending: boolean; filtered?: boolean
}) {
  return <section className="annual-document-total" aria-label={`${label} de ${year}`} aria-busy={pending}>
    <span className="annual-total-label">{label} · {year}{filtered ? ' · filtros actuales' : ''}</span>
    {error ? <strong>Total no disponible</strong> : data ? data.totals.length ? data.totals.map((total) =>
      <strong key={total.currency}>{currencyLabel(total)}</strong>,
    ) : <strong>Sin documentos</strong> : <span>Cargando total…</span>}
  </section>
}

export function AnnualMonthAccordion({ month, first = false, noun, children, onOpenChange }: PropsWithChildren<{
  month: AnnualDocumentMonth; first?: boolean; noun: string; onOpenChange?: (open: boolean) => void
}>) {
  const [open, setOpen] = useState(first)
  return <details className="month-group-accordion annual-month" open={open} onToggle={(event) => { setOpen(event.currentTarget.open); onOpenChange?.(event.currentTarget.open) }}>
    <summary><span className="month-group-title"><ChevronRight className="annual-month-chevron" size={18} aria-hidden="true" />{monthLabel(month.month)}</span><span className="month-group-summary"><span>{month.count} {noun}{month.count === 1 ? '' : 's'}</span>{month.totals.map((total) => <span key={total.currency}>{currencyLabel(total)}</span>)}</span></summary>
    {children}
  </details>
}


export function AnnualMonthList<T extends { id: string }>({ token, tenantId, endpoint, parameters, month, first, noun, children, onRowsChange }: {
  token: string; tenantId: string; endpoint: 'invoices' | 'payables'; parameters: URLSearchParams;
  month: AnnualDocumentMonth; first: boolean; noun: string; children: (items: T[]) => ReactNode;
  onRowsChange?: (month: string, items: T[]) => void
}) {
  const [open, setOpen] = useState(first)
  const query = useInfiniteQuery({
    queryKey: [endpoint, tenantId, 'annual-month', parameters.toString(), month],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) => fetchAnnualDocumentMonthPage<T>(token, endpoint, parameters, month.month, pageParam, signal),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
    enabled: open,
    staleTime: 60_000,
  })
  const items = query.data?.pages.flatMap((page) => page.items) ?? []
  const invalid = items.length > month.count || new Set(items.map((item) => item.id)).size !== items.length || (query.isSuccess && !query.hasNextPage && items.length !== month.count)
  useEffect(() => {
    onRowsChange?.(month.month, open && !query.error && !invalid ? items : [])
    // Query pages are stable until a page changes. The parent callback may change on render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query.data, query.error, invalid, open, month.month])
  return <AnnualMonthAccordion month={month} first={first} noun={noun} onOpenChange={setOpen}>
    {open ? <>
      {query.isPending ? <p className="annual-month-loading" aria-busy="true">Cargando documentos de {monthLabel(month.month)}…</p> : null}
      {query.error || invalid ? <div className="annual-list-retry"><p className="form-error" role="alert">{query.error?.message ?? 'El listado cambió durante la consulta. Vuelve a cargar este mes.'}</p><ErpButton onClick={() => void query.refetch()}>Volver a cargar el mes</ErpButton></div> : null}
      {!query.isPending && !query.error && !invalid ? children(items) : null}
      {query.isSuccess && !invalid ? <div className="annual-month-pagination"><span>{items.length} de {month.count} documentos cargados</span>{query.hasNextPage ? <ErpButton disabled={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>{query.isFetchingNextPage ? 'Cargando más…' : 'Cargar más'}</ErpButton> : null}</div> : null}
    </> : null}
  </AnnualMonthAccordion>
}
