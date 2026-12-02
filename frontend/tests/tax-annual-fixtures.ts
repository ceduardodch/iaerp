import type { TaxAnnualAmounts, TaxAnnualSummary, TaxAnnualTotals } from '../src/api'

const emptyAmounts: TaxAnnualAmounts = { salesBase: null, purchasesTaxedBase: null, purchasesUntaxedBase: null, netBase: null, receivedIvaWithheld: null, emittedIvaWithheld100: null, receivedIncomeTaxWithheld: null, receivedIsdWithheld: null, nonObjectSalesBase: null }
export function annualTaxFixture(year = 2026): TaxAnnualSummary {
  const amount: TaxAnnualAmounts = { ...emptyAmounts, salesBase: '1000.00', purchasesTaxedBase: '200.00', purchasesUntaxedBase: '100.00', netBase: '700.00', receivedIvaWithheld: '20.00', nonObjectSalesBase: '50.00', emittedIvaWithheld100: '5.00' }
  const zero = Object.fromEntries(Object.entries(amount).map(([key, value]) => [key, value === null ? null : '0.00'])) as TaxAnnualAmounts
  const months = Array.from({ length: 12 }, (_, index) => ({
    month: index + 1, periodId: null, periodStatus: index < 2 ? 'DECLARADO' : null,
    filing: index < 2 ? { id: `filing-${index}`, caseId: '44444444-4444-4444-8444-444444444444', version: index === 0 ? 2 : 1, filedOn: `${year}-03-10`, declarationDocumentId: `pdf-${index}`, fields: [{ code: '419', label: 'Ventas netas', amount: index === 0 ? '1000.00' : '0.00', page: 2 }] } : null,
    declared: index === 0 ? amount : index === 1 ? zero : { ...emptyAmounts },
    recorded: index === 0 ? { ...amount, salesBase: '900.00', netBase: '600.00', receivedIncomeTaxWithheld: '12.00' } : index === 1 ? zero : { ...emptyAmounts },
    difference: index === 0 ? { ...zero, salesBase: '100.00', netBase: '100.00' } : index === 1 ? zero : { ...emptyAmounts },
    documentCount: index === 0 ? 3 : 0, preliminary: false, limitations: [],
  }))
  const totals = Object.fromEntries(Object.entries(amount).map(([key, value]) => [key, { amount: null, knownAmount: value, knownMonths: value === null ? 0 : 2 }])) as TaxAnnualTotals
  return { year, currency: 'USD', availableYears: [2025, 2026], months, totals: { declared: totals, recorded: totals, difference: totals }, mapping: { version: 'sri104-2025', verifiedFromYear: 2025, sourceUrl: 'https://www.sri.gob.ec/', fieldCodes: { salesBase: ['419'] } }, limitations: ['Resumen sintético de presentaciones registradas.'] }
}

export function emptyAnnualTaxFixture(year: number): TaxAnnualSummary {
  const fixture = annualTaxFixture(year)
  const totals = Object.fromEntries(Object.keys(emptyAmounts).map(key => [key, { amount: null, knownAmount: null, knownMonths: 0 }])) as TaxAnnualTotals
  return { ...fixture, months: fixture.months.map(month => ({ ...month, periodStatus: null, filing: null, declared: { ...emptyAmounts }, recorded: { ...emptyAmounts }, difference: { ...emptyAmounts }, documentCount: 0 })), totals: { declared: totals, recorded: totals, difference: totals } }
}
