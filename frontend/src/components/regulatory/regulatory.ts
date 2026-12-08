import { apiRequest } from '../../api'

export const authorityLabels = {
  SRI: 'SRI',
  SCVS: 'Superintendencia de Compañías',
  MUNICIPIO: 'Municipio',
  OTRO: 'Otros organismos',
}
export const documentRoles = {
  DECLARATION: 'Declaración',
  RECEIPT: 'Acuse',
  ANNEX: 'Anexo',
  PAYMENT: 'Comprobante de pago',
  COMMUNICATION: 'Comunicación oficial',
}
export type Authority = keyof typeof authorityLabels
export type DocumentRole = keyof typeof documentRoles
export type CaseEntry = {
  id: string
  authority: Authority
  obligation: string
  year: number
  periodLabel: string
  jurisdiction: string | null
  taxPeriodId?: string | null
  status: 'PENDING' | 'FILED'
}
export type DocumentEntry = {
  id: string
  identityStatus: 'MATCHED' | 'MISMATCH' | 'UNREADABLE'
  confirmationBlocked?: boolean
  evidenceId: string
  filename: string
  role: DocumentRole
  sha256: string
}
export type FiledAmount = { code: string; label: string; amount: string; page: number }
export type Filing = {
  id: string
  version: number
  supersedesId: string | null
  reference: string
  filedOn: string
  reason: string | null
  declarationDocumentId: string
  receiptDocumentId: string
  amounts: FiledAmount[]
  confirmedBy: string
}
export type CaseDetail = CaseEntry & { documents: DocumentEntry[]; filings: Filing[] }
export const casePath = '/regulatory/cases'

export async function listCases(token: string, signal: AbortSignal): Promise<CaseEntry[]> {
  const rows: CaseEntry[] = []
  const limit = 100
  while (true) {
    const page = await apiRequest<CaseEntry[]>(token, casePath + '?limit=' + limit + '&offset=' + rows.length, { signal })
    rows.push(...page)
    if (page.length < limit) return rows
  }
}

export function save<T>(token: string, path: string, key: string, payload: FormData | object, signal?: AbortSignal) {
  return apiRequest<T>(token, path, {
    method: 'POST', signal,
    headers: { 'Idempotency-Key': key },
    body: payload instanceof FormData ? payload : JSON.stringify(payload),
  })
}

export type NameTarget =
  | { kind: 'folder'; path: string[] }
  | { kind: 'case' | 'document'; id: string }

export type NameIndex = {
  folders: { path: string[]; name: string }[]
  cases: { id: string; name: string }[]
  documents: { id: string; name: string }[]
}

export function displayNames(index?: NameIndex) {
  const folders = new Map(index?.folders?.map(f => [JSON.stringify(f.path), f.name]))
  const cases = new Map(index?.cases?.map(c => [c.id, c.name]))
  const documents = new Map(index?.documents?.map(d => [d.id, d.name]))
  return {
    folder(path: string[]) {
      return folders.get(JSON.stringify(path))
        ?? (path.length === 1 ? authorityLabels[path[0] as Authority] : path[path.length - 1] ?? '')
    },
    case(row: CaseEntry) { return cases.get(row.id) ?? row.periodLabel },
    document(doc: DocumentEntry) { return documents.get(doc.id) ?? doc.filename },
  }
}

export type DisplayNames = ReturnType<typeof displayNames>

export function folderPath(row: CaseEntry): string[] {
  return [row.authority, ...(row.jurisdiction ? [row.jurisdiction] : []), row.obligation, String(row.year)]
}

export function updateName(index: NameIndex, target: NameTarget, name: string): NameIndex {
  if (target.kind === 'folder') {
    const key = JSON.stringify(target.path)
    return { ...index, folders: [...index.folders.filter(entry => JSON.stringify(entry.path) !== key), { path: target.path, name }] }
  }
  const collection = target.kind === 'case' ? 'cases' : 'documents'
  return { ...index, [collection]: [...index[collection].filter(entry => entry.id !== target.id), { id: target.id, name }] }
}

type ReadingField = {
  key: 'ruc' | 'company' | 'authority' | 'period' | 'filedOn' | 'reference'
  label: string
  value: string
  page: number
}

export type PdfReading = {
  documentId: string
  status: 'READABLE' | 'PARTIAL' | 'UNREADABLE' | 'MISMATCH'
  identityStatus: DocumentEntry['identityStatus']
  periodMismatch: boolean
  conflictingFields?: string[]
  pageCount: number
  fields: ReadingField[]
  amounts: FiledAmount[]
  warnings: string[]
}

export const readingField = (reading: PdfReading | undefined, key: ReadingField['key']) =>
  reading?.fields.find(field => field.key === key)?.value

export const ambiguousFiling = (reading?: PdfReading) =>
  reading?.conflictingFields?.some(key => key === 'period' || key === 'filedOn') ?? false

export function availableDocuments(detail: CaseDetail, role: DocumentEntry['role']) {
  const used = new Set(detail.filings.flatMap(f => [f.declarationDocumentId, f.receiptDocumentId]))
  const usedHashes = new Set(detail.documents.filter(doc => used.has(doc.id)).map(doc => doc.sha256))
  return detail.documents.filter(doc => doc.role === role && !doc.confirmationBlocked && doc.identityStatus === 'MATCHED' && !usedHashes.has(doc.sha256))
}
