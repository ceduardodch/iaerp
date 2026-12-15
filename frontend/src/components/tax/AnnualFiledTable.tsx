import { useQuery } from '@tanstack/react-query'
import { apiRequest, type TaxAnnualAmounts, type TaxAnnualMetricTotal, type TaxAnnualMonth, type TaxAnnualSummary } from '../../api'
import { regulatoryCaseHref } from '../../utils/regulatoryLink'
import { decimalLabel, fiscalCents, formatCents } from '../../utils/annualDocuments'
import { ErpButton, ErpDataTable, ErpPanel, ErpStatusBadge } from '../erp'

const months = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']
type Metric = keyof TaxAnnualAmounts
const money = (value: string) => `$${decimalLabel(value)}`
function Amount({ month, metric }: { month: TaxAnnualMonth; metric: Metric }) {
  const value = month.declared[metric]
  const recorded = month.recorded[metric]
  const difference = month.difference[metric]
  return <span className="tax-annual-value"><strong>{value === null ? <><span aria-hidden="true">—</span><span className="sr-only">{month.filing ? 'Sin casillero' : 'Sin presentación registrada'}</span></> : money(value)}</strong>
    {recorded !== null && <small>IAERP {money(recorded)}</small>}
    {difference !== null && <small>Diferencia {money(difference)}</small>}
  </span>
}
function Total({ value }: { value: TaxAnnualMetricTotal }) {
  return <span className="tax-annual-value"><strong>{value.amount !== null ? money(value.amount) : value.knownAmount !== null ? money(value.knownAmount) : 'Sin datos declarados'}</strong>
    <small>{value.knownMonths}/12 meses{value.amount === null && value.knownAmount !== null ? ' · subtotal conocido' : ''}</small>
  </span>
}
// Comparar únicamente meses con los tres casilleros, aunque las columnas
// individuales tengan coberturas distintas. Se suman centavos exactos.
function FiledTotals({ rows }: { rows: TaxAnnualMonth[] }) {
  let sales = 0n
  let purchases = 0n
  let count = 0
  const display = (value: bigint) => money(formatCents(value))
  for (const month of rows) {
    const { salesBase, purchasesTaxedBase, purchasesUntaxedBase } = month.declared
    if (!month.filing || salesBase == null || purchasesTaxedBase == null || purchasesUntaxedBase == null) continue
    sales += fiscalCents(salesBase)
    purchases += fiscalCents(purchasesTaxedBase) + fiscalCents(purchasesUntaxedBase)
    count++
  }
  return count ? <>
    <p className="fine-print">{count === 12 ? 'Total anual' : 'Subtotal'} · {count}/12 meses con ventas y ambas bases de compras en el 104 vigente</p>
    <dl className="annual-totals" aria-label="Bases comparables del 104">
      <div><dt>Ventas declaradas</dt><dd>{display(sales)}</dd></div>
      <div><dt>Compras declaradas</dt><dd>{display(purchases)}</dd></div>
      <div><dt>Ventas − compras</dt><dd>{display(sales - purchases)}</dd></div>
    </dl>
  </> : <p className="fine-print">Sin meses con bases completas para comparar ventas y compras declaradas.</p>
}

export function AnnualFiledTable({ token, tenantId, year, active }: { token: string; tenantId: string; year: number; active: boolean }) {
  const query = useQuery({
    queryKey: ['tax', tenantId, 'annual-summary', year], enabled: active,
    queryFn: ({ signal }) => apiRequest<TaxAnnualSummary>(token, `/tax/annual-summary?year=${year}`, { signal }),
  })
  const data = query.data
  return <ErpPanel className="tax-filed-panel" title={`Declaraciones presentadas · ${year}`}>
    <p className="fine-print">Fuente principal: Formulario 104 presentado vigente de cada mes. Importes en USD, sin IVA. Total = ventas declaradas menos compras con IVA y sin IVA; es una diferencia de bases, no una utilidad ni un impuesto. Las retenciones se muestran aparte.</p>
    {query.isPending && <p role="status">Cargando declaraciones del año…</p>}
    {query.error && <div className="annual-list-retry"><p className="form-error" role="alert">No se pudo consultar el resumen: {query.error.message}</p><ErpButton onClick={() => void query.refetch()}>Volver a cargar el resumen</ErpButton></div>}
    {data && !query.error && <>
      {year >= data.mapping.verifiedFromYear && <FiledTotals rows={data.months} />}
      {year < data.mapping.verifiedFromYear && <p className="form-warning" role="alert">El mapeo de casilleros no está verificado para {year}. Consulta los campos originales en el expediente; no se estiman valores faltantes.</p>}
      <p className="fine-print tax-matrix-scroll-help">Desliza la tabla para ver compras, retenciones y total.</p>
      <ErpDataTable ariaLabel={`Declaraciones mensuales de ${year}`} rows={data.months} rowKey={month => String(month.month)} className="tax-filed-annual-table"
        columns={[
          { header: 'Mes', mobileLabel: 'Mes', cell: month => <strong>{months[month.month - 1]}</strong> },
          { header: 'Presentación', mobileLabel: 'Presentación', cell: month => month.filing ? <><ErpStatusBadge tone="success">Presentado · v{month.filing.version}</ErpStatusBadge><small>{month.filing.filedOn}</small><a href={regulatoryCaseHref(month.filing.caseId)}>Ver expediente</a>{month.preliminary && <small>IAERP preliminar</small>}</> : <ErpStatusBadge tone="neutral"><span aria-hidden="true">Sin registro</span><span className="sr-only">Sin presentación registrada</span></ErpStatusBadge> },
          { header: 'Ventas declaradas (104:419)', mobileLabel: 'Ventas declaradas (104:419)', cell: month => <Amount month={month} metric="salesBase" /> },
          { header: 'Compras con IVA', mobileLabel: 'Compras con IVA', cell: month => <Amount month={month} metric="purchasesTaxedBase" /> },
          { header: 'Compras sin IVA', mobileLabel: 'Compras sin IVA', cell: month => <Amount month={month} metric="purchasesUntaxedBase" /> },
          { header: 'Retención IVA recibida (104:609)', mobileLabel: 'Retención IVA recibida (104:609)', cell: month => <><Amount month={month} metric="receivedIvaWithheld" />{month.recorded.receivedIncomeTaxWithheld !== null && <small>Renta · IAERP {money(month.recorded.receivedIncomeTaxWithheld)}</small>}</> },
          { header: 'Total de bases', mobileLabel: 'Total de bases', className: 'tax-annual-net', cell: month => <Amount month={month} metric="netBase" /> },
        ]}
        footerCells={[
          'Total / subtotal conocido', 'Cobertura por columna',
          <Total key="salesBase" value={data.totals.declared.salesBase} />, <Total key="purchasesTaxedBase" value={data.totals.declared.purchasesTaxedBase} />,
          <Total key="purchasesUntaxedBase" value={data.totals.declared.purchasesUntaxedBase} />, <Total key="receivedIvaWithheld" value={data.totals.declared.receivedIvaWithheld} />,
          <Total key="netBase" value={data.totals.declared.netBase} />,
        ]} />
      <p className="fine-print">Diferencia = declarado menos IAERP. «Sin presentación registrada» indica que no hay una presentación vigente en IAERP; no confirma su estado ante el SRI; «Sin casillero» indica que falta el valor verificado. Los meses sin dato no se toman como cero.</p>
      <details className="tax-tools-disclosure"><summary>Fuentes, casilleros y retenciones separadas</summary>
        <ul>{Object.entries(data.mapping.fieldCodes).map(([metric, codes]) => <li key={metric}>{({ salesBase: 'Ventas declaradas', purchasesTaxedBase: 'Compras con IVA', purchasesUntaxedBase: 'Compras sin IVA', netBase: 'Total de bases', receivedIvaWithheld: 'IVA retenido recibido', emittedIvaWithheld100: 'IVA retenido del 100% efectuado', nonObjectSalesBase: 'Ventas no objeto/exentas' } as Record<string, string>)[metric] ?? metric}: {codes.join(', ') || 'Sin casillero en este formulario'}</li>)}</ul>
        <p>Ventas usa el casillero 419. Las ventas no objeto/exentas (441) se conservan aparte y no se añaden a 419. Renta e ISD provienen de documentos de IAERP y no se atribuyen al Formulario 104.</p>
        <ErpDataTable ariaLabel={`Respaldo del resumen ${year}`} rows={data.months.filter(month => month.filing)} rowKey={month => String(month.month)} columns={[
          { header: 'Mes', mobileLabel: 'Mes', cell: month => months[month.month - 1] },
          { header: 'Ventas no objeto/exentas (441)', mobileLabel: 'Ventas no objeto/exentas (441)', cell: month => month.declared.nonObjectSalesBase === null ? 'Sin casillero' : money(month.declared.nonObjectSalesBase) },
          { header: 'Retención IVA del 100% efectuada (731)', mobileLabel: 'Retención IVA del 100% efectuada (731)', cell: month => month.declared.emittedIvaWithheld100 === null ? 'Sin casillero' : money(month.declared.emittedIvaWithheld100) },
          { header: 'Casilleros verificados', mobileLabel: 'Casilleros verificados', cell: month => <ul>{month.filing?.fields.map(field => <li key={field.code}>{field.code}: {money(field.amount)} · página {field.page}</li>)}</ul> },
        ]} />
        <p>Mapeo {data.mapping.version} · verificado desde {data.mapping.verifiedFromYear}. <a href={data.mapping.sourceUrl} target="_blank" rel="noopener noreferrer">Consultar fuente del SRI</a></p>
        {data.limitations.length > 0 && <ul>{data.limitations.map(item => <li key={item}>{item}</li>)}</ul>}
        {data.months.filter(month => month.limitations.length).map(month => <p key={month.month}>{months[month.month - 1]}: {month.limitations.join(' ')}</p>)}
      </details>
    </>}
  </ErpPanel>
}
