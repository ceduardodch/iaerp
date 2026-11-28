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

export function save<T>(token: string, path: string, key: string, payload: FormData | object) {
  return apiRequest<T>(token, path, {
    method: 'POST',
    headers: { 'Idempotency-Key': key },
    body: payload instanceof FormData ? payload : JSON.stringify(payload),
  })
}
