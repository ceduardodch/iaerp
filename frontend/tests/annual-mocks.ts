import type { Page } from '@playwright/test'

type Row = {
  id: string; issueDate: string; total: string; currency?: string; status?: string;
  partyId?: string; supplierId?: string | null; supplierName?: string | null; description?: string;
  documentNumber?: string | null; sequential?: string; category?: string; type?: string;
  taxClassification?: string; internalClassification?: string; fiscalDocumentId?: string | null;
}

function totals(rows: Row[], purchases: boolean) {
  return [...new Set(rows.map((row) => row.currency ?? 'USD'))].sort().map((currency) => {
    const group = rows.filter((row) => (row.currency ?? 'USD') === currency)
    const cents = group.filter((row) => !purchases || row.status !== 'VOIDED').reduce((sum, row) => {
      const [whole, fraction = '00'] = row.total.split('.')
      return sum + BigInt(whole!) * 100n + BigInt(fraction.padEnd(2, '0'))
    }, 0n)
    return { currency, count: group.length, total: `${cents / 100n}.${String(cents % 100n).padStart(2, '0')}` }
  })
}

/** Synthetic annual API for existing transport-mocked flows; production aggregates stay server-owned. */
export async function mockAnnualDocuments(page: Page, endpoint: 'invoices' | 'payables', getRows: () => Row[]) {
  const requested: Array<{ year: string; month: string | null; cursor: string | null; query: URLSearchParams }> = []
  await page.route(new RegExp(`/api/v1/${endpoint}/annual(?:/\\d{4}-\\d{2})?(?:\\?.*)?$`), (route) => {
    const url = new URL(route.request().url())
    const month = /\/annual\/(\d{4}-\d{2})$/.exec(url.pathname)?.[1] ?? null
    const year = month?.slice(0, 4) ?? url.searchParams.get('year') ?? '2026'
    const query = url.searchParams
    requested.push({ year, month, cursor: query.get('cursor'), query })
    let rows = getRows().filter((row) => row.issueDate?.slice(0, 4) === year)
    const allYearRows = rows
    if (query.get('partyId')) rows = rows.filter((row) => (endpoint === 'invoices' ? row.partyId : row.supplierId) === query.get('partyId'))
    if (query.get('status')) rows = rows.filter((row) => endpoint === 'payables' && query.get('status') === 'OPEN' ? row.status === 'OPEN' || row.status === 'PARTIAL' : row.status === query.get('status'))
    if (query.get('documentType')) rows = rows.filter((row) => row.type === query.get('documentType'))
    if (query.get('taxClassification')) rows = rows.filter((row) => row.taxClassification === query.get('taxClassification'))
    if (query.get('internalClassification')) rows = rows.filter((row) => row.internalClassification === query.get('internalClassification'))
    if (query.get('q')) rows = rows.filter((row) => [row.supplierName, row.description, row.documentNumber, row.sequential, row.category].join(' ').toLowerCase().includes(query.get('q')!.toLowerCase()))
    if (month) {
      rows = rows.filter((row) => row.issueDate.slice(0, 7) === month)
      const offset = Number(query.get('cursor') ?? 0)
      return route.fulfill({ json: { items: rows.slice(offset, offset + 100), nextCursor: rows.length > offset + 100 ? String(offset + 100) : null } })
    }
    return route.fulfill({ json: {
      year: Number(year), availableYears: [...new Set([Number(year), ...getRows().map((row) => Number(row.issueDate.slice(0, 4)))])],
      totalCount: rows.length, totals: totals(rows, endpoint === 'payables'),
      linkedFiscalDocumentIds: allYearRows.flatMap((row) => row.fiscalDocumentId ? [row.fiscalDocumentId] : []),
      months: [...new Set(rows.map((row) => row.issueDate.slice(0, 7)))].sort().reverse().map((group) => {
        const items = rows.filter((row) => row.issueDate.slice(0, 7) === group)
        return { month: group, count: items.length, totals: totals(items, endpoint === 'payables') }
      }),
    } })
  })
  return requested
}
