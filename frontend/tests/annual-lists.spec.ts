import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import { mockAnnualDocuments } from './annual-mocks'
import { navigateToSection } from './navigation'

const invoice = (id: string, issueDate: string, total = '115.00', extra: object = {}) => ({
  id, issueDate, total, currency: 'USD', type: 'INVOICE', status: 'AUTHORIZED', sequential: id,
  partyId: 'customer-a', establishmentId: 'est-a', emissionPointId: 'point-a',
  subtotal: total, tax: '0.00', accessKey: null, reason: null, lines: [], retentionTotal: '0.00',
  analyticAssignments: [], collectionEnabled: false, ...extra,
})
const purchase = (id: string, issueDate: string, total = '115.00', extra: object = {}) => ({
  id, issueDate, total, openAmount: total, currency: 'USD', description: `Compra ${id}`, category: 'Servicios',
  supplierName: 'Proveedor de prueba', supplierId: 'supplier-a', documentType: 'INVOICE',
  documentNumber: id, dueDate: null, status: 'OPEN', taxClassification: 'DEDUCTIBLE_CONFIRMED',
  internalClassification: 'REAL', evidenceStatus: 'FISCAL_XML', analyticAssignments: [], ...extra,
})

async function setup(page: Page, rows: ReturnType<typeof invoice>[] | ReturnType<typeof purchase>[], endpoint: 'invoices' | 'payables', configure?: () => Promise<void>) {
  await page.route('**/api/v1/**', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/v1/dev/token', (route) => route.fulfill({ json: { accessToken: 'synthetic-token' } }))
  await page.route('**/api/v1/context', (route) => route.fulfill({ json: {
    tenantId: '11111111-1111-4111-8111-111111111111', name: 'Empresa de prueba', roles: ['owner'],
    scopes: ['context:read', 'invoices:read', 'invoices:write', 'payables:read', 'payables:write', 'tax:read', 'tax:write'],
    automationWritesEnabled: false,
  } }))
  const requests = await mockAnnualDocuments(page, endpoint, () => rows)
  await configure?.()
  await page.goto('/')
  await page.getByRole('button', { name: 'Continuar', exact: true }).click()
  await navigateToSection(page, endpoint === 'invoices' ? 'Facturas' : 'Compras')
  return requests
}

function totalRegion(page: Page, endpoint: 'invoices' | 'payables', year = 2026) {
  return page.getByRole('region', { name: `${endpoint === 'invoices' ? 'Total de documentos' : 'Total vigente'} de ${year}`, exact: true })
}

test.beforeEach(async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-12-02T15:00:00Z'))
  await page.emulateMedia({ reducedMotion: 'reduce' })
})

for (const endpoint of ['invoices', 'payables'] as const) {
  test(`${endpoint}: año actual, acordeones y total completo con meses cerrados sin descargar`, async ({ page }, testInfo) => {
    const row = endpoint === 'invoices' ? invoice : purchase
    const requests = await setup(page, [row('nov', '2026-11-03', '30.00'), row('ene', '2026-01-31', '70.00'), row('old', '2025-12-31', '999.00')], endpoint)
    await expect(page.getByRole('combobox', { name: endpoint === 'invoices' ? 'Año' : 'Año de compras', exact: true })).toHaveValue('2026')
    await expect(totalRegion(page, endpoint)).toContainText('USD 100,00')
    await expect(page.getByText('2 registros', { exact: true })).toBeVisible()
    await expect(page.getByText(endpoint === 'invoices' ? 'nov' : 'Compra nov', { exact: true })).toBeVisible()
    expect(requests.filter((r) => r.month).map((r) => r.month)).toEqual(['2026-11'])
    await page.screenshot({ path: `/private/tmp/iaerp-${endpoint}-annual-${testInfo.project.name}.png`, fullPage: true })
    const january = page.locator('summary').filter({ hasText: 'enero de 2026' })
    await january.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByText(endpoint === 'invoices' ? 'ene' : 'Compra ene', { exact: true })).toBeVisible()
    expect(requests.filter((r) => r.month).map((r) => r.month)).toEqual(['2026-11', '2026-01'])
    await page.keyboard.press('Space')
    await expect(page.getByText(endpoint === 'invoices' ? 'ene' : 'Compra ene', { exact: true })).toBeHidden()
    await page.keyboard.press('Enter')
    await expect(page.getByText(endpoint === 'invoices' ? 'ene' : 'Compra ene', { exact: true })).toBeVisible()
    expect(requests.filter((r) => r.month)).toHaveLength(2)
    await expect(totalRegion(page, endpoint)).toContainText('USD 100,00')
    const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
    expect(axe.violations).toEqual([])
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1)
  })

  test(`${endpoint}: cambiar año reemplaza lista y total, sin mezclar documentos`, async ({ page }) => {
    const row = endpoint === 'invoices' ? invoice : purchase
    await setup(page, [row('new', '2026-12-01', '25.00'), row('old', '2025-04-30', '40.01')], endpoint)
    await expect(totalRegion(page, endpoint)).toContainText('USD 25,00')
    await page.getByRole('combobox', { name: endpoint === 'invoices' ? 'Año' : 'Año de compras', exact: true }).selectOption('2025')
    await expect(totalRegion(page, endpoint, 2025)).toContainText('USD 40,01')
    await expect(page.getByText(endpoint === 'invoices' ? 'old' : 'Compra old', { exact: true })).toBeVisible()
    await expect(page.getByText(endpoint === 'invoices' ? 'new' : 'Compra new', { exact: true })).toHaveCount(0)
  })

  test(`${endpoint}: más de100 documentos usa Cargar más y conserva el total del servidor`, async ({ page }) => {
    const row = endpoint === 'invoices' ? invoice : purchase
    const rows = Array.from({ length: 105 }, (_, index) => row(`doc-${index}`, '2026-12-01', '0.01'))
    const requests = await setup(page, rows, endpoint)
    await expect(page.getByText('100 de 105 documentos cargados', { exact: true })).toBeVisible()
    await expect(totalRegion(page, endpoint)).toContainText('USD 1,05')
    expect(requests.filter((r) => r.month)).toHaveLength(1)
    await page.getByRole('button', { name: 'Cargar más', exact: true }).click()
    await expect(page.getByText('105 de 105 documentos cargados', { exact: true })).toBeVisible()
    await expect(page.getByText(endpoint === 'invoices' ? 'doc-104' : 'Compra doc-104', { exact: true })).toBeVisible()
    expect(requests.filter((r) => r.month).at(-1)?.cursor).toBe('100')
    await expect(totalRegion(page, endpoint)).toContainText('USD 1,05')
  })
}

test('Facturas separa monedas e incluye notas de crédito y céntimos grandes exactos', async ({ page }) => {
  await setup(page, [invoice('usd', '2026-12-01', '90071992547409.91'), invoice('nc', '2026-12-01', '0.01', { type: 'CREDIT_NOTE' }), invoice('eur', '2026-12-01', '50.03', { currency: 'EUR' })], 'invoices')
  await expect(totalRegion(page, 'invoices')).toContainText('USD 90.071.992.547.409,92')
  await expect(totalRegion(page, 'invoices')).toContainText('EUR 50,03')
  await expect(page.getByRole('row').filter({ hasText: 'eur' })).toContainText('EUR 50,03')
  await expect(page.getByRole('row').filter({ hasText: 'usd' })).toContainText('90.071.992.547.409,91')
})

test('Compras conserva filtros, anulación y selección sólo de meses abiertos', async ({ page }) => {
  const requests = await setup(page, [purchase('open', '2026-12-01', '40.00'), purchase('paid', '2026-12-01', '60.00', { status: 'SETTLED', openAmount: '0.00' }), purchase('voided', '2026-11-01', '99.00', { status: 'VOIDED' })], 'payables')
  await expect(totalRegion(page, 'payables')).toContainText('USD 100,00')
  await page.getByRole('combobox', { name: 'Estado', exact: true }).selectOption('OPEN')
  await expect(totalRegion(page, 'payables')).toContainText('USD 40,00')
  await expect(page.getByText('Compra paid', { exact: true })).toHaveCount(0)
  expect(requests.at(-1)?.query.get('status')).toBe('OPEN')
  await page.getByRole('combobox', { name: 'Estado', exact: true }).selectOption('VOIDED')
  await expect(totalRegion(page, 'payables')).toContainText('USD 0,00')
  await expect(page.getByText('Compra voided', { exact: true })).toBeVisible()
  await expect(page.getByRole('checkbox', { name: 'Seleccionar compra voided', exact: true })).toBeDisabled()
})

test('Compras plegar100 seleccionadas permite seleccionar otro mes y cambiar año limpia lote', async ({ page }) => {
  await setup(page, [...Array.from({ length: 100 }, (_, index) => purchase(`sel-${index}`, '2026-12-01', '0.01')), purchase('other', '2026-11-01', '1.00')], 'payables')
  await page.getByRole('checkbox', { name: 'Seleccionar las 100 compras visibles', exact: true }).check()
  await expect(page.getByText('100 seleccionadas', { exact: true })).toBeVisible()
  await page.locator('summary').filter({ hasText: 'diciembre de 2026' }).click()
  await page.locator('summary').filter({ hasText: 'noviembre de 2026' }).click()
  const other = page.getByRole('checkbox', { name: 'Seleccionar compra other', exact: true })
  await expect(other).toBeEnabled()
  await other.check()
  await expect(page.getByText('1 seleccionada', { exact: true })).toBeVisible()
  await page.getByRole('combobox', { name: 'Año de compras', exact: true }).selectOption('2025')
  await expect(page.getByText('1 seleccionada', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Editar selección', exact: true })).toHaveCount(0)
})

test('Resumen caído muestra total no disponible sin sumar filas ni fingir cero', async ({ page }) => {
  await setup(page, [invoice('one', '2026-12-01', '115.00')], 'invoices')
  await page.route('**/api/v1/invoices/annual?**', (route) => route.fulfill({ status: 503, json: { detail: 'Resumen temporalmente no disponible' } }))
  await page.getByRole('combobox', { name: 'Año', exact: true }).selectOption('2025')
  await expect(totalRegion(page, 'invoices', 2025)).toContainText('Total no disponible')
  await expect(totalRegion(page, 'invoices', 2025)).not.toContainText('0,00')
  await expect(page.getByRole('alert')).toContainText('Resumen temporalmente no disponible')
})

test('El año fiscal usa Guayaquil aunque el navegador esté en Tokio y UTC haya cambiado de año', async ({ browser }) => {
  const context = await browser.newContext({ timezoneId: 'Asia/Tokyo' })
  const page = await context.newPage()
  await page.clock.setFixedTime(new Date('2027-01-01T02:30:00Z'))
  await setup(page, [invoice('january', '2026-01-31', '1.00')], 'invoices')
  await expect(page.getByRole('combobox', { name: 'Año', exact: true })).toHaveValue('2026')
  await expect(page.locator('summary')).toContainText('enero de 2026')
  await context.close()
})


test('Compras enlaza SRI de otro año sin perder desglose, pagos ni tags', async ({ page }) => {
  const fiscal = { id: 'fiscal-cross-year', docType: 'FACTURA', issueDate: '2026-02-02', documentNumber: '001-001-000000099', supplierName: 'Proveedor de prueba', supplierIdentification: '1799999999001', subtotal: '100.00', taxTotal: '15.00', total: '115.00', paymentMethods: ['20'], isPreliminary: false, lifecycleStatus: 'ACTIVE', taxes: [{ sriTaxCode: '2', taxBracket: 'GRAVADO', rate: '15.00', baseAmount: '100.00', taxAmount: '15.00' }] }
  const account = purchase('cross-year', '2025-12-31', '115.00', { fiscalDocumentId: fiscal.id, status: 'PARTIAL', openAmount: '50.00', taxClassification: 'DEDUCTIBLE_PENDING_REVIEW', analyticAssignments: [{ classificationId: 'project', classificationName: 'Proyecto', valueId: 'north', path: [{ id: 'north', name: 'Norte' }] }] })
  await setup(page, [account], 'payables', async () => {
    await page.route('**/api/v1/payables', (route) => route.fulfill({ json: [account] }))
    await page.route(/\/api\/v1\/tax\/purchases(?:\?.*)?$/, (route) => {
      const year = new URL(route.request().url()).searchParams.get('year')
      return route.fulfill({ json: !year || year === '2026' ? [fiscal] : [] })
    })
  })
  await page.getByRole('combobox', { name: 'Año de compras', exact: true }).selectOption('2025')
  await expect(page.getByRole('button', { name: 'Anular compra cross-year', exact: true })).toBeVisible()
  await expect(page.getByText('Gravado 15,00%', { exact: true })).toBeVisible()
  await page.getByRole('combobox', { name: 'Año de compras', exact: true }).selectOption('2026')
  await page.getByRole('tab', { name: /Pendientes SRI/ }).click()
  await expect(page.getByText(fiscal.documentNumber, { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Revisar', exact: true }).click()
  await expect(page.getByText('Pago ya registrado', { exact: true })).toBeVisible()
  await expect(page.getByText('Tags conservados', { exact: true })).toBeVisible()
  await expect(page.getByText('Proyecto: Norte', { exact: true })).toBeVisible()
  await expect(page.getByText(/Se conserva el estado actual.*saldo \$50,00/)).toBeVisible()
})

test('Compras no presenta como sin cuenta una anulación enlazada a un mes cerrado', async ({ page }) => {
  const fiscal = { id: 'cancelled-linked', docType: 'FACTURA', issueDate: '2026-01-03', documentNumber: '001-001-000000088', supplierName: 'Proveedor de prueba', total: '99.00', lifecycleStatus: 'CANCELLED', taxes: [] }
  const requests = await setup(page, [purchase('recent', '2026-12-01', '1.00'), purchase('closed-linked', '2026-01-03', '99.00', { status: 'VOIDED', fiscalDocumentId: fiscal.id })], 'payables', async () => {
    await page.route(/\/api\/v1\/tax\/purchases(?:\?.*)?$/, (route) => route.fulfill({ json: [fiscal] }))
  })
  await expect(totalRegion(page, 'payables')).toContainText('USD 1,00')
  expect(requests.filter((request) => request.month).map((request) => request.month)).toEqual(['2026-12'])
  await expect(page.getByRole('heading', { name: 'Anuladas sin cuenta por pagar' })).toHaveCount(0)
  await page.getByRole('combobox', { name: 'Estado', exact: true }).selectOption('OPEN')
  await expect(page.locator('summary')).toHaveCount(1)
  await expect(page.getByRole('heading', { name: 'Anuladas sin cuenta por pagar' })).toHaveCount(0)
})

for (const endpoint of ['invoices', 'payables'] as const) {
  test(`${endpoint}: fallo de página permite reintentar y conserva total completo`, async ({ page }) => {
    const row = endpoint === 'invoices' ? invoice : purchase
    let failing = true
    await setup(page, [row('retry', '2026-12-01', '100.00')], endpoint, async () => {
      await page.route(`**/api/v1/${endpoint}/annual/2026-12?**`, (route) => failing
        ? route.fulfill({ status: 503, json: { detail: 'Página temporalmente no disponible' } })
        : route.fallback())
    })
    await expect(page.getByRole('alert')).toContainText('Página temporalmente no disponible')
    await expect(totalRegion(page, endpoint)).toContainText('USD 100,00')
    await expect(page.getByText(endpoint === 'invoices' ? 'retry' : 'Compra retry', { exact: true })).toHaveCount(0)
    failing = false
    await page.getByRole('button', { name: 'Volver a cargar el mes', exact: true }).click()
    await expect(page.getByText('1 de 1 documentos cargados', { exact: true })).toBeVisible()
    await expect(page.getByText(endpoint === 'invoices' ? 'retry' : 'Compra retry', { exact: true })).toHaveCount(1)
    await expect(totalRegion(page, endpoint)).toContainText('USD 100,00')
  })
}

test('Cambiar año descarta el resumen tardío del año anterior y su selección', async ({ page }) => {
  let release!: () => void
  const gate = new Promise<void>((resolve) => { release = resolve })
  let started = false
  let finished = false
  await setup(page, [purchase('current', '2026-12-01', '10.00'), purchase('late', '2025-01-01', '999.00')], 'payables', async () => {
    await page.route('**/api/v1/payables/annual?year=2025', async (route) => {
      started = true
      await gate
      await route.fulfill({ json: { year: 2025, availableYears: [2025, 2026], totalCount: 1, totals: [{ currency: 'USD', count: 1, total: '999.00' }], months: [{ month: '2025-01', count: 1, totals: [{ currency: 'USD', count: 1, total: '999.00' }] }], linkedFiscalDocumentIds: [] } }).catch(() => {})
      finished = true
    })
  })
  await page.getByRole('checkbox', { name: 'Seleccionar compra current', exact: true }).check()
  await page.getByRole('combobox', { name: 'Año de compras', exact: true }).selectOption('2025')
  await expect.poll(() => started).toBe(true)
  await page.getByRole('combobox', { name: 'Año de compras', exact: true }).selectOption('2026')
  release()
  await expect.poll(() => finished).toBe(true)
  await expect(totalRegion(page, 'payables')).toContainText('USD 10,00')
  await expect(page.getByText('Compra current', { exact: true })).toBeVisible()
  await expect(page.getByText('Compra late', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('checkbox', { name: 'Seleccionar compra current', exact: true })).not.toBeChecked()
  await expect(page.getByRole('button', { name: 'Editar selección', exact: true })).toHaveCount(0)
})

test('Banco espera todas las cuentas y no permite conciliar tras fallo hasta reintentar', async ({ page }) => {
  let failing = true
  await setup(page, [purchase('account', '2026-12-01', '10.00')], 'payables', async () => {
    await page.route('**/api/v1/payables', (route) => failing ? route.fulfill({ status: 503, json: { detail: 'Cuentas no disponibles' } }) : route.fulfill({ json: [purchase('historic', '2024-01-01')] }))
  })
  await page.getByRole('tab', { name: 'Banco', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Cuentas no disponibles')
  await expect(page.getByRole('button', { name: 'Revisar movimientos', exact: true })).toHaveCount(0)
  failing = false
  await page.getByRole('button', { name: 'Volver a cargar las cuentas', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Revisar movimientos', exact: true })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Compras registradas · total vigente de 2026', exact: true })).toContainText('USD 10,00')
})
