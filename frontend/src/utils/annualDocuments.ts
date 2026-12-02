import type { AnnualCurrencyTotal } from '../api'

export function fiscalYear(): number {
  return Number(new Intl.DateTimeFormat('en-US', { year: 'numeric', timeZone: 'America/Guayaquil' }).format(new Date()))
}

/** Display a server Decimal without rounding a binary floating-point value. */
export function decimalLabel(value: string): string {
  const match = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(value)
  if (!match) return 'Importe no disponible'
  return `${match[1]}${new Intl.NumberFormat('es-EC').format(BigInt(match[2]!))},${(match[3] ?? '').padEnd(2, '0')}`
}

export function currencyLabel(total: Pick<AnnualCurrencyTotal, 'currency' | 'total'>): string {
  return `${total.currency} ${decimalLabel(total.total)}`
}

export function monthLabel(month: string): string {
  return /^\d{4}-\d{2}$/.test(month)
    ? new Date(`${month}-01T12:00:00-05:00`).toLocaleDateString('es-EC', { month: 'long', year: 'numeric', timeZone: 'America/Guayaquil' })
    : 'Sin fecha'
}
