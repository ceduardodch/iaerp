import { annualTaxFixture } from './tax-annual-fixtures'
import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import { mockDashboardEndpoints } from './dashboard-mocks'
import { navigateToSection } from './navigation'

// Sección tributaria (ADR 0012): valores listos para copiar, distinción entre
// campos "para pegar" y "solo control", y aviso explícito cuando los datos son
// preliminares. La API va mockeada: la pantalla no calcula nada por su cuenta.

const PERIOD_ID = '33333333-3333-4333-8333-333333333333'
const HISTORICAL_ID = '88888888-8888-4888-8888-888888888888'

const demoInvoice = {
  id: '55555555-5555-4555-8555-555555555555',
  direction: 'RECIBIDO',
  docType: 'FACTURA',
  accessKey: '3011202501099999999900120010100000079561234567818',
  issueDate: '2025-11-30',
  counterpartyName: 'PROVEEDOR DEMO CIA LTDA',
  subtotal: '276.30',
  taxTotal: '0.00',
  total: '276.30',
  paymentMethods: ['20'],
  isPreliminary: false,
}

const summary = {
  periodId: PERIOD_ID,
  year: 2025,
  month: 11,
  status: 'LISTO_REVISAR',
  documentCount: 3,
  isPreliminary: true,
  preliminaryReasons: [
    '1 comprobante(s) sin detalle confirmado: carga su XML autorizado antes de declarar.',
  ],
  pendingPurchaseCount: 1,
  pendingPurchaseSubtotal: '276.30',
  pendingPurchaseTaxTotal: '0.00',
  pendingPurchaseTotal: '276.30',
  amounts: {
    ventasBrutas: '1836.00',
    ivaGenerado: '275.40',
    comprasGravadasBase: '13.13',
    comprasTarifaCeroBase: '276.30',
    comprasExentasBase: '18.50',
    comprasNoObjetoBase: '7.25',
    ivaCreditoTributario: '1.97',
    retencionesIvaRecibidas: '32.80',
    retencionesRentaRecibidas: '8.59',
    retencionesIsdRecibidas: '25.13',
    saldoAPagar: '240.63',
    creditoAFavor: '0.00',
  },
  fields: [
    {
      fieldCode: '401',
      label: 'Ventas locales gravadas con tarifa distinta de 0%',
      sourceKey: 'ventasGravadasBase',
      isPaste: true,
      value: '1836.00',
      documentCount: 1,
      needsReview: false,
    },
    {
      fieldCode: '564',
      label: 'Crédito tributario aplicable según proporcionalidad o contabilidad',
      sourceKey: 'ivaCreditoTributario',
      isPaste: true,
      value: '1.97',
      documentCount: 1,
      needsReview: true,
    },
    {
      fieldCode: '609',
      label: 'Retenciones de IVA que le efectuaron',
      sourceKey: 'retencionesIvaRecibidas',
      isPaste: true,
      value: '32.80',
      documentCount: 1,
      needsReview: false,
    },
    {
      fieldCode: '507',
      label: 'Total de adquisiciones y pagos (confirmar contra el formulario vigente)',
      sourceKey: 'comprasTotalesBase',
      isPaste: false,
      value: '289.43',
      documentCount: 2,
      needsReview: true,
    },
  ],
}

const annualDashboard = {
  trend: [],
  currentMonth: {
    year: 2025,
    month: 11,
    authorizedSalesTotal: '1836.00',
    authorizedSalesCount: 1,
    evidencedSalesTotal: '1836.00',
    evidencedSalesCount: 1,
    purchasesTotal: '315.18',
    purchaseCount: 3,
    ivaGenerated: '275.40',
    ivaCredit: '1.97',
    retainedIva: '32.80',
    ivaPayable: '240.63',
    ivaCreditBalance: '0.00',
    isPreliminary: true,
    preliminaryReasons: [],
    needsAccountingReview: true,
  },
  annual: {
    year: 2025,
    salesBase: '12000.00',
    documentedPurchasesBase: '4826.30',
    documentaryDifference: '7173.70',
    deductiblePurchasesBase: '4300.00',
    nonDeductiblePurchasesBase: '250.00',
    pendingReviewPurchasesBase: '276.30',
    resultBeforeAdjustments: '7700.00',
    incomeTaxWithheld: '860.25',
    ivaWithheld: '320.80',
    isdWithheld: '52.25',
    declaredSalesBase: '10000.00',
    declaredDeductiblePurchasesBase: '3500.00',
    declaredResultBeforeAdjustments: '6500.00',
    declaredIncomeTaxWithheld: '700.00',
    declaredMonthCount: 10,
    lastDeclaredMonth: 10,
    estimatedIncomeTaxRate: null,
    declaredEstimatedIncomeTax: null,
    projectedEstimatedIncomeTax: null,
    declaredEstimatedBalance: null,
    projectedEstimatedBalance: null,
    estimateReason: 'Selecciona un escenario de tarifa en pantalla; IAERP no infiere la tarifa por el RUC.',
    pendingReviewDocumentCount: 1,
    preliminaryDocumentCount: 1,
    refundStatus: 'REVIEW_AT_ANNUAL_CLOSE',
    refundMessage: 'Hay retenciones de renta registradas como crédito. Solo existe un posible saldo a favor si, al declarar el año, superan el impuesto causado.',
    limitations: [
      'Hay 1 compra(s) pendientes de confirmar como deducibles o no deducibles.',
      'IAERP no calcula una tarifa de renta hasta tener el perfil fiscal y los ajustes del cierre.',
    ],
    months: Array.from({ length: 12 }, (_, index) => ({
      month: index + 1,
      status: index < 10 ? 'DECLARADO' : index === 10 ? 'LISTO_REVISAR' : 'SIN_PERIODO',
      isDeclared: index < 10,
      salesBase: index === 10 ? '1836.00' : '0.00',
      deductiblePurchasesBase: index === 10 ? '13.13' : '0.00',
      incomeTaxWithheld: index === 10 ? '8.59' : '0.00',
    })),
  },
}

async function mockApi(page: Page) {
  let historicalApproved = false
  let recoveryStarted = false
  await page.route('**/api/v1/dev/token', (route) =>
    route.fulfill({ json: { accessToken: 'test-token' } }),
  )
  await mockDashboardEndpoints(page)
  await page.route('**/api/v1/tax/annual-summary?**', route => route.fulfill({ json: annualTaxFixture(Number(new URL(route.request().url()).searchParams.get('year'))) }))
  await page.route('**/api/v1/tax/dashboard**', (route) => {
    const hasScenario = new URL(route.request().url()).searchParams.get('income_tax_rate') === '25'
    return route.fulfill({
      json: hasScenario ? {
        ...annualDashboard,
        annual: {
          ...annualDashboard.annual,
          estimatedIncomeTaxRate: '25.00',
          declaredEstimatedIncomeTax: '1625.00',
          projectedEstimatedIncomeTax: '1925.00',
          declaredEstimatedBalance: '925.00',
          projectedEstimatedBalance: '1064.75',
          estimateReason: 'Escenario manual al 25 %. No incluye conciliación tributaria ni ajustes del cierre y no es una liquidación del SRI.',
        },
      } : annualDashboard,
    })
  })
  await page.route('**/api/v1/context', (route) => route.fulfill({
    json: {
      tenantId: '11111111-1111-4111-8111-111111111111',
      ruc: '1799999999001',
      name: 'IAERP Demo',
      roles: ['owner'],
      scopes: ['context:read', 'tax:read', 'tax:write'],
      automationWritesEnabled: false,
      defaultPaymentTermsDays: 0,
    },
  }))
  for (const path of ['parties', 'products', 'tax-categories', 'establishments', 'emission-points', 'invoices']) {
    await page.route(`**/api/v1/${path}`, (route) => route.fulfill({ json: [] }))
  }
  await page.route('**/api/v1/tax/ats/customer-types', (route) => route.fulfill({ json: {} }))
  await page.route('**/api/v1/tax/periods', (route) => route.fulfill({
    json: [
      { id: PERIOD_ID, year: 2025, month: 11, obligationType: 'IVA', status: 'LISTO_REVISAR' },
      { id: '44444444-4444-4444-8444-444444444444', year: 2024, month: 12, obligationType: 'IVA', status: 'DECLARADO' },
    ],
  }))
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/iva`, (route) =>
    route.fulfill({ json: summary }),
  )
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/documents`, (route) => route.fulfill({
    json: [
      demoInvoice,
      {
        id: '66666666-6666-4666-8666-666666666666',
        direction: 'RECIBIDO',
        docType: 'RETENCION',
        accessKey: '1011202507066666666600120010010000023643121521411',
        issueDate: '2025-12-20',
        counterpartyName: 'CLIENTE AGENTE DEMO',
        subtotal: '0.00',
        taxTotal: '0.00',
        total: '0.00',
        isPreliminary: true,
      },
    ],
  }))
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/xml-recovery`, (route) => {
    if (route.request().method() === 'POST') recoveryStarted = true
    return route.fulfill({
      json: recoveryStarted ? {
        id: '12121212-1212-4212-8212-121212121212',
        taxPeriodId: PERIOD_ID,
        status: 'COMPLETED',
        totalCount: 1,
        processedCount: 1,
        recoveredCount: 1,
        items: [],
        unavailableCount: 0,
        failedCount: 0,
      } : null,
    })
  })
  await page.route(
    `**/api/v1/tax/periods/${PERIOD_ID}/historical-tax-candidates`,
    (route) => route.fulfill({
      json: [{
        id: HISTORICAL_ID,
        documentNumber: '706768646',
        accessKey: '1105202601179311319200120010017067686461391703815',
        issueDate: '2026-05-11',
        customerName: 'UNIVERSIDAD DEMO',
        subtotal: '1836.00',
        taxTotal: '275.40',
        total: '2111.40',
        approved: historicalApproved,
        xmlOriginalMissing: true,
      }],
    }),
  )
  await page.route(
    `**/api/v1/tax/periods/${PERIOD_ID}/historical-tax-candidates/${HISTORICAL_ID}/approve`,
    async (route) => {
      historicalApproved = true
      await route.fulfill({
        json: {
          id: '99999999-9999-4999-8999-999999999999',
          direction: 'EMITIDO',
          docType: 'FACTURA',
          issueDate: '2026-05-11',
          counterpartyName: 'UNIVERSIDAD DEMO',
          subtotal: '1836.00',
          taxTotal: '275.40',
          total: '2111.40',
          paymentMethods: ['20'],
          isPreliminary: false,
        },
      })
    },
  )
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/ats`, (route) => route.fulfill({
    json: {
      id: '77777777-7777-4777-8777-777777777777',
      taxPeriodId: PERIOD_ID,
      annexType: 'ATS',
      status: 'GENERADO',
      version: 1,
      downloadUrl: 'https://private.example/AT112025.zip',
    },
  }))
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/status`, async (route) => {
    const request = route.request().postDataJSON() as { targetStatus: string }
    await route.fulfill({
      json: {
        id: PERIOD_ID,
        year: 2025,
        month: 11,
        obligationType: 'IVA',
        status: request.targetStatus,
      },
    })
  })
  await page.route('**/api/v1/tax/annexes/77777777-7777-4777-8777-777777777777/issues', (route) => route.fulfill({ json: [] }))
}

async function openMonthlyTools(page: Page) {
  await page.getByRole('tab', { name: 'Declaración mensual', exact: true }).click()
  await page.locator('.tax-upload-disclosure > summary').click()
  await page.locator('.tax-ats-disclosure > summary').click()
}

test.beforeEach(async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-12-02T15:00:00Z'))
  await page.addInitScript(() => sessionStorage.clear())
  await mockApi(page)
  await page.goto('/')
  await page.getByRole('button', { name: 'Continuar' }).click()
  await navigateToSection(page, 'Tributario')
  await openMonthlyTools(page)
  await expect(page.getByRole('heading', { name: 'Tributario' })).toBeVisible()
})

test('volver a elegir Tributario desde el menú abre el resumen anual', async ({ page }) => {
  await expect(page.locator('#tax-section-month')).toBeVisible()
  await navigateToSection(page, 'Tributario')
  await expect(page.getByRole('tabpanel', { name: 'Resumen anual' })).toBeVisible()
})

test('muestra los periodos agrupados por año', async ({ page }) => {
  const picker = page.locator('.tax-period-picker > summary')
  await expect(picker).toContainText('Noviembre 2025')
  await picker.click()
  await expect(page.getByText('2025', { exact: true })).toBeVisible()
  await expect(page.getByText('2024', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /Noviembre/ })).toBeVisible()
})

test('organiza Tributario en pestañas con un solo panel visible y foco por teclado', async ({ page }) => {
  const navigation = page.getByRole('tablist', { name: 'Secciones de Tributario' })
  await expect(navigation.getByRole('tab', { name: 'Declaración mensual' })).toHaveAttribute('aria-selected', 'true')
  await expect(page.locator('#tax-section-month')).toBeVisible()
  await expect(page.locator('#tax-section-year')).toBeHidden()
  await expect(page.locator('#tax-section-retentions')).toBeHidden()
  await navigation.getByRole('tab', { name: 'Resumen anual' }).click()
  await expect(page.getByRole('tabpanel', { name: 'Resumen anual' })).toBeVisible()
  await expect(page.locator('#tax-section-month')).toBeHidden()
  await navigation.getByRole('tab', { name: 'Resumen anual' }).focus()
  await page.keyboard.press('End')
  await expect(navigation.getByRole('tab', { name: 'Retenciones', exact: true })).toBeFocused()
  await expect(page.locator('#tax-section-retentions')).toBeVisible()
})

test('muestra el avance anual sin presentar una declaración definitiva', async ({ page }) => {
  await page.getByRole('tab', { name: 'Resumen anual', exact: true }).click()
  await page.getByRole('combobox', { name: 'Año fiscal', exact: true }).selectOption('2025')
  await page.locator('.tax-model-disclosure > summary').click()
  const panel = page.locator('#tax-section-year')
  await expect(panel).toContainText('Ventas · meses con IVA presentado')
  await expect(panel).toContainText('$10.000,00')
  await expect(panel).toContainText('Compras deducibles · meses con IVA presentado')
  await expect(panel).toContainText('$3.500,00')
  await expect(panel).toContainText('Compras por revisar')
  await expect(panel).toContainText('no sustituye la declaración anual de renta')
  const totals = panel.getByLabel('Avance mensual del año fiscal 2025').locator('tfoot')
  await expect(totals).toBeVisible()
  await expect(totals).toContainText('$12.000,00')
  await expect(totals).toContainText('$4.826,30')
  await expect(totals).toContainText('$7.173,70')
  await page.getByLabel('Escenario de renta').selectOption('25')
  await expect(page.locator('#tax-income-pulse')).toContainText('Escenario manual al 25 %')
  await expect(page.locator('#tax-income-pulse')).toContainText('Saldo estimado del año')
  const control = page.getByRole('region', { name: 'Resultado documental de IAERP' })
  await expect(control).toContainText('$1.925,00')
  await expect(control).toContainText('$1.064,75')
  await page.getByLabel('Escenario de renta').selectOption('CUSTOM')
  await page.getByLabel('Tarifa fija (%)').fill('101')
  await control.getByRole('button', { name: 'Aplicar' }).click()
  await expect(control).not.toContainText('Renta estimada al')
  await page.getByLabel('Tarifa fija (%)').fill('25')
  await control.getByRole('button', { name: 'Aplicar' }).click()
  await expect(control).toContainText('Renta estimada al 25 %')
  await page.getByRole('combobox', { name: 'Año fiscal', exact: true }).selectOption('2024')
  await expect(page.getByLabel('Escenario de renta')).toHaveValue('NONE')
})

test('explica el posible saldo a favor sin afirmar que ya procede una devolución', async ({ page }) => {
  await page.getByRole('tab', { name: 'Retenciones', exact: true }).click()
  const panel = page.locator('#tax-section-retentions')
  await expect(panel).toContainText('Retenciones de renta registradas en el año')
  await expect(panel).toContainText('$860,25')
  await expect(panel.getByText('ISD retenido en el año').locator('..')).toContainText('$52,25')
  await expect(panel).toContainText('Revisar al cierre anual')
  await expect(panel).toContainText('posible saldo a favor')
  await expect(panel.getByRole('alert')).toContainText('1 comprobante(s)')
  await expect(panel.getByRole('alert')).toContainText('Carga sus XML')
})

test('la vista one-page anual funciona en celular sin fallas de accesibilidad', async ({ page }) => {
  await page.getByRole('tab', { name: 'Resumen anual', exact: true }).click()
  await page.getByRole('combobox', { name: 'Año fiscal', exact: true }).selectOption('2025')
  await page.locator('.tax-model-disclosure > summary').click()
  await page.setViewportSize({ width: 390, height: 844 })
  const panel = page.locator('#tax-section-year')
  await expect(panel).toBeVisible()
  const salesCell = panel.locator('td[data-label="Ventas"]').first()
  await expect(salesCell).toHaveAttribute('data-label', 'Ventas')
  await expect(panel.locator('td[data-label="Compras deducibles"]').first())
    .toHaveAttribute('data-label', 'Compras deducibles')
  await expect(panel.locator('td[data-label="Retención de renta"]').first())
    .toHaveAttribute('data-label', 'Retención de renta')
  expect(await salesCell.evaluate((cell) => getComputedStyle(cell, '::before').content))
    .toContain('Ventas')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  const results = await new AxeBuilder({ page }).include('.tax-section-tabs').include('#tax-section-year').analyze()
  expect(results.violations).toEqual([])
})

test('muestra el error del tablero también dentro de Retenciones', async ({ page }) => {
  await page.unroute('**/api/v1/tax/dashboard**')
  await page.route('**/api/v1/tax/dashboard**', (route) => route.fulfill({
    status: 500,
    json: { detail: 'No se pudo calcular el tablero tributario.' },
  }))
  await page.reload()
  await page.getByRole('button', { name: 'Continuar' }).click()
  await navigateToSection(page, 'Tributario')
  await openMonthlyTools(page)
  await page.getByRole('tab', { name: 'Retenciones', exact: true }).click()
  await expect(page.locator('#tax-section-retentions').getByRole('alert')).toBeVisible()
})

test('muestra los valores del formulario con dos decimales', async ({ page }) => {
  const row = page.getByRole('row', { name: /401/ })
  await expect(row).toContainText('1836.00')
  // Punto decimal, sin separador de miles.
  await expect(row).not.toContainText('1,836')

  await expect(page.getByRole('row', { name: /609/ })).toContainText('32.80')
})

test('separa los campos para pegar de los que el SRI autocalcula', async ({ page }) => {
  // 401 y 609 son para copiar: tienen botón.
  await expect(page.getByRole('button', { name: 'Copiar campo 401' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Copiar campo 609' })).toBeVisible()
  // 507 es solo control: aparece en la tabla de control, sin botón de copiar.
  await expect(page.getByRole('button', { name: 'Copiar campo 507' })).toHaveCount(0)
  await expect(page.getByText('Solo control (el SRI los calcula)')).toBeVisible()
})

test('exige confirmar el criterio tributario antes de copiar el campo 564', async ({ page }) => {
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/iva`, (route) => route.fulfill({
    json: { ...summary, isPreliminary: false, preliminaryReasons: [] },
  }))
  await page.reload()
  await page.getByRole('button', { name: 'Continuar' }).click()
  await navigateToSection(page, 'Tributario')
  await openMonthlyTools(page)

  let confirmation = ''
  page.on('dialog', async (dialog) => {
    confirmation = dialog.message()
    await dialog.dismiss()
  })
  await page.getByRole('button', { name: 'Copiar campo 564' }).click()
  await expect.poll(() => confirmation).toContain('factor de proporcionalidad')
})

test('advierte cuando los datos son preliminares', async ({ page }) => {
  const warning = page.locator('#tax-section-month').getByRole('alert')
  await expect(warning).toContainText('Aún no está listo para declarar')
  await expect(warning).toContainText('carga su XML autorizado antes de declarar')
  await expect(page.getByRole('button', { name: 'Copiar campo 401' })).toBeDisabled()
})

test('lleva desde el periodo preliminar a cargar el ZIP de XML', async ({ page }) => {
  const input = page.getByLabel('Archivos del mes (XML, TXT o ZIP · hasta 50)')
  await page.getByRole('button', { name: 'Cargar XML o ZIP', exact: true }).click()
  await expect(input).toBeFocused()
})

test('recupera los XML faltantes desde el SRI y muestra el resultado', async ({ page }) => {
  await page.getByRole('button', { name: 'Completar XML desde el SRI' }).click()
  const status = page.getByRole('status').filter({ hasText: 'Última búsqueda en el SRI terminada' })
  await expect(status).toContainText('1 de 1 revisados')
  await expect(status).toContainText('1 recuperados')
})

test('permite buscar la retención pendiente de diciembre después de recuperar cinco XML', async ({ page }) => {
  const decemberId = '77777777-3333-4333-8333-333333333333'
  const decemberPath = `**/api/v1/tax/periods/${decemberId}`
  const december = { id: decemberId, year: 2026, month: 12, obligationType: 'IVA', status: 'EVIDENCIA_INCOMPLETA' }
  await page.route('**/api/v1/tax/periods', route => route.fulfill({ json: [december] }))
  await page.route(decemberPath + '/iva', route => route.fulfill({ json: {
    ...summary, periodId: decemberId, year: 2026, month: 12, status: december.status,
    pendingPurchaseCount: 0, pendingPurchaseSubtotal: '0.00', pendingPurchaseTaxTotal: '0.00', pendingPurchaseTotal: '0.00',
  } }))
  await page.route(decemberPath + '/documents', route => route.fulfill({ json: [{
    id: '88888888-3333-4333-8333-333333333333', direction: 'RECIBIDO', docType: 'RETENCION',
    accessKey: '0112202607179999999900120010020000000011234567811', issueDate: '2026-12-01',
    counterpartyName: 'FARCOMED · prueba', subtotal: '0.00', taxTotal: '0.00', total: '0.00',
    isPreliminary: true, analyticAssignments: [],
  }] }))
  let searches = 0
  await page.route(decemberPath + '/xml-recovery', route => {
    if (route.request().method() === 'POST') searches += 1
    return route.fulfill({ json: {
      id: searches ? 'new-job' : 'old-job', taxPeriodId: decemberId, status: searches ? 'RUNNING' : 'COMPLETED',
      totalCount: searches ? 1 : 5, processedCount: searches ? 0 : 5, recoveredCount: searches ? 0 : 5,
      unavailableCount: 0, failedCount: 0, items: [],
    } })
  })
  await page.reload()
  await page.getByRole('button', { name: 'Continuar' }).click()
  await navigateToSection(page, 'Tributario')
  await openMonthlyTools(page)
  await expect(page.getByText('Retenciones recibidas pendientes de XML: 1.')).toBeVisible()
  await expect(page.locator('.tax-recovery-status')).toContainText('5 recuperados')
  await page.getByRole('button', { name: 'Completar XML desde el SRI' }).click()
  await expect(page.getByRole('button', { name: 'Buscando XML…' })).toBeDisabled()
  await expect(page.locator('.tax-recovery-status')).toContainText('0 de 1 revisados')
  expect(searches).toBe(1)
})

test('la cuenta de consulta ve los pendientes sin poder descargar ni subir XML', async ({ page }) => {
  await page.route('**/api/v1/context', route => route.fulfill({ json: {
    tenantId: '11111111-1111-4111-8111-111111111111', ruc: '1799999999001', name: 'Consulta',
    roles: ['viewer'], scopes: ['context:read', 'tax:read'], automationWritesEnabled: false, defaultPaymentTermsDays: 0,
  } }))
  await page.reload()
  await page.getByRole('button', { name: 'Continuar' }).click()
  await navigateToSection(page, 'Tributario')
  await page.getByRole('tab', { name: 'Declaración mensual', exact: true }).click()
  await expect(page.getByText('Tu acceso a la recuperación de XML es de solo lectura.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Completar XML desde el SRI' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Cargar XML o ZIP' })).toHaveCount(0)
  await expect(page.locator('.tax-upload-disclosure')).toHaveCount(0)
})

test('excluye los XML de otro receptor de los pendientes y del reintento', async ({ page }) => {
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/xml-recovery`, route => route.fulfill({
    json: {
      id: '12121212-1212-4212-8212-121212121212', taxPeriodId: PERIOD_ID,
      status: 'COMPLETED', totalCount: 1, processedCount: 1, recoveredCount: 0,
      unavailableCount: 0, failedCount: 1, blockedReceiverCount: 1,
      items: [{ documentId: '55555555-5555-4555-8555-555555555555', status: 'FAILED', failureReason: 'RECEIVER_MISMATCH' }],
    },
  }))
  await page.getByRole('button', { name: 'Completar XML desde el SRI' }).click()
  const status = page.locator('.tax-recovery-status')
  await expect(status).toContainText('1 con otro receptor')
  await expect(status).toContainText('1 comprobante(s) del período excluidos')
  await expect(status).not.toContainText('volver a intentar')
  await expect(status.locator('.tax-recovery-missing')).toHaveCount(0)
})

test('identifica los comprobantes que el SRI no pudo recuperar', async ({ page }) => {
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/documents`, route =>
    route.fulfill({ json: [{ ...demoInvoice, isPreliminary: true }] }),
  )
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/xml-recovery`, (route) =>
    route.fulfill({
      json: {
        id: '12121212-1212-4212-8212-121212121212',
        taxPeriodId: PERIOD_ID,
        status: 'COMPLETED',
        totalCount: 1,
        processedCount: 1,
        recoveredCount: 0,
        unavailableCount: 1,
        failedCount: 0,
        items: [{
          documentId: '55555555-5555-4555-8555-555555555555',
          status: 'UNAVAILABLE', failureReason: 'SRI_TIMEOUT',
        }],
      },
    }),
  )
  await page.getByRole('button', { name: 'Completar XML desde el SRI' }).click()
  const missing = page.locator('.tax-recovery-missing')
  await missing.getByText('Ver 1 comprobante(s) pendientes').click()
  await expect(missing).toContainText('PROVEEDOR DEMO CIA LTDA')
  await expect(missing).toContainText('$276.30')
  await expect(missing).toContainText('El SRI tardó demasiado en responder.')
  await expect(page.getByRole('button', { name: 'Completar XML desde el SRI' })).toBeEnabled()
  const results = await new AxeBuilder({ page }).include('.tax-recovery-status').analyze()
  expect(results.violations).toEqual([])
})

test('separa las compras por tratamiento de IVA', async ({ page }) => {
  const summaryPanel = page
    .getByRole('heading', { name: 'Resumen del periodo' })
    .locator('xpath=ancestor::section[1]')
  await expect(summaryPanel).toContainText('Compras gravadas con IVA')
  await expect(summaryPanel).toContainText('$13.13')
  await expect(summaryPanel).toContainText('Compras con tarifa 0 %')
  await expect(summaryPanel).toContainText('$276.30')
  await expect(summaryPanel).toContainText('Compras exentas de IVA')
  await expect(summaryPanel).toContainText('$18.50')
  await expect(summaryPanel).toContainText('Compras no objeto de IVA')
  await expect(summaryPanel).toContainText('$7.25')
})

test('muestra el total de compras cargadas que aún esperan XML', async ({ page }) => {
  const pending = page.getByText('Compras pendientes de XML (1)')
  await expect(pending).toBeVisible()
  await expect(pending.locator('xpath=..')).toContainText('$276.30')
})

test('separa la retención de renta del IVA mensual', async ({ page }) => {
  const summaryPanel = page.getByText('Retenciones de renta (no entran al IVA)')
  await expect(summaryPanel).toBeVisible()
  await expect(page.getByRole('definition').filter({ hasText: '8.59' })).toBeVisible()
})

test('separa cada comprobante y muestra su ID IAERP', async ({ page }) => {
  await expect(page.getByText('Compras recibidas', { exact: true })).toBeVisible()
  await expect(page.getByText('Retenciones recibidas', { exact: true })).toBeVisible()
  await page.locator('summary').filter({ hasText: 'Compras recibidas' }).click()
  await page.locator('summary').filter({ hasText: 'PROVEEDOR DEMO' }).click()
  await page.locator('details').filter({ hasText: 'Retenciones recibidas' }).locator('summary').click()
  const retentionCard = page.locator('article').filter({ hasText: 'Retención' })
  await expect(retentionCard).toContainText('Preliminar')

  const invoiceCard = page.locator('article').filter({ hasText: 'PROVEEDOR DEMO' })
  await expect(invoiceCard).toContainText('Confirmado')
  await expect(invoiceCard).toContainText('Transferencia')
  await expect(invoiceCard).toContainText('ID IAERP')
  await expect(invoiceCard).toContainText('55555555-5555-4555-8555-555555555555')
  await expect(invoiceCard).toContainText('Clave SRI')
  await expect(invoiceCard.getByRole('button', { name: /Copiar ID IAERP/ })).toBeVisible()
})

test('genera el ATS y ofrece su descarga privada', async ({ page }) => {
  await page.getByRole('button', { name: 'Generar ATS' }).click()
  await expect(page.locator('#tax-section-month').getByRole('status')).toContainText('ATS v1 generado')
  await expect(page.getByRole('link', { name: 'Descargar ZIP' })).toHaveAttribute(
    'href',
    'https://private.example/AT112025.zip',
  )
})

test('aprueba un RIDE histórico solo para IVA y ATS con respaldo bancario', async ({ page }) => {
  const panel = page
    .getByRole('heading', { name: 'Excepciones ATS · XML original faltante' })
    .locator('xpath=ancestor::section[1]')
  await expect(panel).toContainText('706768646')
  await expect(panel).toContainText('1836.00')
  const approve = page.getByRole('button', { name: 'Aprobar excepción IVA/ATS' })
  await expect(approve).toBeDisabled()
  await page.getByLabel('Respaldo de transferencia bancaria').fill(
    'Estado bancario mayo 2026, transferencia neta respaldada',
  )
  page.once('dialog', (dialog) => dialog.accept())
  await approve.click()
  await expect(page.getByText('Aprobada para ATS')).toBeVisible()
})

test('exige confirmación antes de dejar el periodo listo para declarar', async ({ page }) => {
  let confirmation = ''
  page.on('dialog', async (dialog) => {
    confirmation = dialog.message()
    await dialog.accept()
  })
  await page.getByRole('button', { name: 'Marcar listo para declarar' }).click()
  await expect.poll(() => confirmation).toContain('revisaste la evidencia')
})

// Carga en bloque: revisar primero, confirmar después. La pantalla no decide
// nada por su cuenta: muestra lo que el servidor clasificó.
const bulkPreview = {
  items: [
    {
      filename: 'Factura (1).xml',
      status: 'OK',
      docType: 'FACTURA',
      direction: 'RECIBIDO',
      accessKey: '3011202501099999999900120010100000079561234567818',
      issueDate: '2025-11-30',
      periodYear: 2025,
      periodMonth: 11,
      counterpartyName: 'PROVEEDOR DEMO CIA LTDA',
      total: '276.30',
      isRetention: false,
    },
    {
      filename: 'Retención (1).xml',
      status: 'OK',
      docType: 'RETENCION',
      direction: 'RECIBIDO',
      issueDate: '2025-11-10',
      periodYear: 2025,
      periodMonth: 11,
      counterpartyName: 'CLIENTE AGENTE DEMO',
      total: '41.39',
      isRetention: true,
    },
    {
      filename: 'Nota de crédito (1).xml',
      status: 'OK',
      docType: 'NOTA_CREDITO',
      direction: 'RECIBIDO',
      issueDate: '2025-11-21',
      periodYear: 2025,
      periodMonth: 11,
      counterpartyName: 'PROVEEDOR DEMO CIA LTDA',
      total: '5.75',
      isRetention: false,
    },
    {
      filename: 'roto.xml',
      status: 'ERROR',
      isRetention: false,
      error: 'Invalid SRI XML',
    },
  ],
  created: 0,
  updated: 0,
  duplicates: 0,
  errors: 1,
  periods: { '2025-11': 3 },
  notes: [],
  retentionCount: 1,
  retentionsApplied: 0,
}

async function selectBulkFiles(page: Page) {
  await page.setInputFiles('input[type="file"]', [
    { name: 'Factura (1).xml', mimeType: 'application/xml', buffer: Buffer.from('<a/>') },
    { name: 'Retención (1).xml', mimeType: 'application/xml', buffer: Buffer.from('<b/>') },
    { name: 'Nota de crédito (1).xml', mimeType: 'application/xml', buffer: Buffer.from('<c/>') },
  ])
}

test('revisa el lote antes de guardar y clasifica cada archivo', async ({ page }) => {
  await page.route('**/api/v1/tax/evidence/bulk', (route) =>
    route.fulfill({ json: bulkPreview }),
  )

  await selectBulkFiles(page)
  await page.getByRole('button', { name: 'Revisar carga' }).click()

  await expect(page.getByText('Previo: esto es lo que se cargará')).toBeVisible()
  // Cada archivo muestra qué es y a qué periodo va.
  const invoiceRow = page.getByRole('row', { name: /Factura \(1\)\.xml/ })
  await expect(invoiceRow).toContainText('FACTURA')
  await expect(invoiceRow).toContainText('Recibido')
  await expect(invoiceRow).toContainText('Noviembre 2025')
  await expect(page.getByRole('row', { name: /Nota de crédito \(1\)\.xml/ }))
    .toContainText('NOTA_CREDITO')
  await expect(page.getByText(
    'Puedes elegir juntos los reportes de facturas, notas de crédito y retenciones.',
  )).toBeVisible()
  // El archivo ilegible se reporta sin abortar el resto.
  await expect(page.getByRole('row', { name: /roto\.xml/ })).toContainText('Invalid SRI XML')
  // Todavía no se guardó nada: sigue ofreciendo confirmar.
  await expect(page.getByRole('button', { name: 'Confirmar carga' })).toBeVisible()
})

test('ofrece aplicar las retenciones a cartera solo si hay retenciones', async ({ page }) => {
  await page.route('**/api/v1/tax/evidence/bulk', (route) =>
    route.fulfill({ json: bulkPreview }),
  )

  await selectBulkFiles(page)
  await page.getByRole('button', { name: 'Revisar carga' }).click()

  const checkbox = page.getByRole('checkbox', { name: /Aplicar 1 retención/ })
  await expect(checkbox).toBeVisible()
  // Por defecto NO se aplica: la cartera solo se toca si se confirma.
  await expect(checkbox).not.toBeChecked()
})

test('confirmar la carga informa lo registrado', async ({ page }) => {
  let applied = false
  await page.route('**/api/v1/tax/evidence/bulk', async (route) => {
    const body = route.request().postData() ?? ''
    if (body.includes('name="apply"') && body.includes('true')) {
      applied = true
      return route.fulfill({
        json: { ...bulkPreview, created: 2, retentionsApplied: 1 },
      })
    }
    return route.fulfill({ json: bulkPreview })
  })

  await selectBulkFiles(page)
  await page.getByRole('button', { name: 'Revisar carga' }).click()
  await page.getByRole('button', { name: 'Confirmar carga' }).click()

  await expect.poll(() => applied).toBe(true)
  await expect(page.getByText('Carga confirmada')).toBeVisible()
  await expect(page.getByText(/Registrados: 2 nuevo/)).toBeVisible()
})

// Expediente: la historia del comprobante en la propia tabla de documentos.
test('despliega la historia del comprobante con retención y cobro', async ({ page }) => {
  await page.route('**/api/v1/tax/documents/*/dossier', (route) => route.fulfill({
    json: {
      documentId: '55555555-5555-4555-8555-555555555555',
      docType: 'FACTURA',
      direction: 'EMITIDO',
      accessKey: '1511202501179999999900120010010000000451234567819',
      issueDate: '2025-11-15',
      counterpartyName: 'CLIENTE DEMO S.A.',
      total: '359.24',
      paymentMethods: ['20'],
      retentions: [
        {
          accessKey: '1011202507066666666600120010010000023643121521411',
          issueDate: '2025-11-20',
          issuerName: 'CLIENTE AGENTE DEMO',
          ivaAmount: '32.80',
          incomeTaxAmount: '8.59',
        },
      ],
      movements: [
        {
          movementType: 'PAYMENT',
          amount: '317.85',
          occurredAt: '2025-11-25T10:00:00Z',
          reference: 'BANCO 998877 | TRX-1',
          bankReference: '998877 | TRX-1',
        },
      ],
      receivableId: '88888888-8888-4888-8888-888888888888',
      receivableStatus: 'SETTLED',
      retainedIva: '32.80',
      retainedIncomeTax: '8.59',
      collectedAmount: '317.85',
      outstandingAmount: '0.00',
      expectedNet: '317.85',
      netDifference: '0.00',
      notes: [],
    },
  }))

  await page.locator('summary').filter({ hasText: 'Compras recibidas' }).click()
  await page.locator('summary').filter({ hasText: 'PROVEEDOR DEMO' }).click()
  await page.getByRole('button', { name: /Ver historia del comprobante/ }).first().click()

  const dossier = page.locator('.tax-dossier')
  await expect(dossier).toBeVisible()
  // La retención se ve con IVA y renta separadas.
  await expect(dossier).toContainText('IVA $32.80')
  await expect(dossier).toContainText('Renta $8.59')
  // El cobro muestra su referencia bancaria.
  await expect(dossier).toContainText('Cobro')
  await expect(dossier).toContainText('Banco · 998877')
  // total − retenciones = neto esperado.
  await expect(dossier).toContainText('Neto esperado')
  await expect(dossier).toContainText('$317.85')
})

test('muestra el ISD bancario en el mes y su expediente sin neto a cobrar', async ({ page }) => {
  await expect(page.getByText('Impuesto a la salida de divisas (ISD) retenido')
    .locator('..')).toContainText('$25.13')
  await page.route('**/api/v1/tax/documents/*/dossier', (route) => route.fulfill({
    json: {
      docType: 'RETENCION', direction: 'RECIBIDO', total: '25.13',
      retainedIva: '0.00', retainedIncomeTax: '0.00', retainedIsd: '25.13',
      retentions: [{
        issueDate: '2025-11-21', issuerName: 'BANCO DEMO', ivaAmount: '0.00',
        incomeTaxAmount: '0.00', isdLines: [{
          sriCode: '4580', baseAmount: '502.50', percentage: '5.0000', retainedAmount: '25.13',
        }],
      }],
      movements: [], receivableId: null, notes: [],
    },
  }))
  const group = page.locator('details').filter({ hasText: 'Retenciones recibidas' })
  await group.locator('summary').click()
  await group.getByRole('button', { name: /Ver historia del comprobante/ }).click()
  const dossier = page.locator('.tax-dossier')
  await expect(dossier).toContainText('ISD 4580 · Base $502.50 · 5 % · Retenido $25.13')
  await expect(dossier.getByText('Retención de ISD').locator('..')).toContainText('$25.13')
  await expect(dossier).not.toContainText('Neto esperado')
  await expect(dossier).not.toContainText('Cobrado')
})


test('usa 20 por defecto al generar ATS sin pedir selección', async ({ page }) => {
  const choice = page.getByRole('combobox', { name: /Forma de pago para ventas sin dato/ })
  await expect(choice).toHaveValue('20')
  const request = page.waitForRequest((req) => req.url().endsWith('/ats') && req.method() === 'POST')
  await page.getByRole('button', { name: 'Generar ATS' }).click()
  expect((await request).postDataJSON()).toEqual({ missingSalesPaymentMethod: '20' })
  await expect(page.getByRole('link', { name: 'Descargar ZIP' })).toBeVisible()
})


test('permite cambiar el valor por defecto a efectivo', async ({ page }) => {
  await page.getByRole('combobox', { name: /Forma de pago para ventas sin dato/ }).selectOption('01')
  const request = page.waitForRequest((req) => req.url().endsWith('/ats') && req.method() === 'POST')
  await page.getByRole('button', { name: 'Generar ATS' }).click()
  expect((await request).postDataJSON()).toEqual({ missingSalesPaymentMethod: '01' })
  await expect(page.getByRole('link', { name: 'Descargar ZIP' })).toBeVisible()
})


test('recuerda la clasificación del cliente extranjero para generar el ATS', async ({ page }) => {
  let confirmed: Record<string, string> = {}
  await page.route('**/api/v1/tax/ats/customer-types', (route) => route.fulfill({ json: confirmed }))
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/documents`, (route) => route.fulfill({
    json: [{
      id: '99999999-9999-4999-8999-999999999999', direction: 'EMITIDO', docType: 'FACTURA',
      issueDate: '2025-11-15', counterpartyIdentification: '12-3456789',
      counterpartyName: 'PERSONA DEMO', subtotal: '100.00', taxTotal: '15.00',
      total: '115.00', paymentMethods: ['20'], isPreliminary: false,
    }],
  }))
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/ats`, async (route) => {
    const body = route.request().postDataJSON()
    expect(body.foreignCustomerTypes).toEqual({ '123456789': '01' })
    confirmed = body.foreignCustomerTypes
    await route.fulfill({ json: {
      id: '77777777-7777-4777-8777-777777777777', taxPeriodId: PERIOD_ID,
      annexType: 'ATS', status: 'GENERADO', version: 2,
      downloadUrl: 'https://private.example/AT112025.zip',
    } })
  })
  await page.reload()
  await page.getByRole('button', { name: 'Continuar' }).click()
  await navigateToSection(page, 'Tributario')
  await openMonthlyTools(page)
  const choice = page.getByRole('combobox', { name: /Tipo de cliente extranjero/ })
  await expect(choice).toHaveValue('')
  await choice.selectOption('01')
  await page.getByRole('button', { name: 'Generar ATS' }).click()
  await expect(page.getByRole('link', { name: 'Descargar ZIP' })).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: 'Continuar' }).click()
  await navigateToSection(page, 'Tributario')
  await openMonthlyTools(page)
  await expect(page.getByRole('combobox', { name: /Tipo de cliente extranjero/ })).toHaveValue('01')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})

test('exige acuse de IVA para registrar la declaración externa sin generar ATS', async ({ page }) => {
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/iva`, (route) => route.fulfill({
    json: {
      ...summary, requiresExternalReview: true, pendingPurchaseCount: 0,
      preliminaryReasons: ['Servicio digital del exterior · Demo · REF-DEMO · USD 240.00.'],
    },
  }))
  let filingBody
  await page.route('**/api/v1/tax/evidence', async (route) => {
    expect(route.request().method()).toBe('POST')
    const form = route.request().postDataBuffer()?.toString() ?? ''
    for (const value of ['ACUSE_IVA_SRI', PERIOD_ID, 'acuse-iva.pdf']) expect(form).toContain(value)
    await route.fulfill({ status: 201, json: { id: 'demo-evidence' } })
  })
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/status`, async (route) => {
    filingBody = route.request().postDataJSON()
    await route.fulfill({ json: { id: PERIOD_ID, status: 'DECLARADO' } })
  })
  await page.reload()
  await page.getByRole('button', { name: 'Continuar' }).click()
  await navigateToSection(page, 'Tributario')
  await openMonthlyTools(page)
  await expect(page.getByRole('button', { name: 'Generar ATS' })).toBeDisabled()
  const register = page.getByRole('button', { name: 'Registrar IVA presentado fuera de IAERP' })
  await expect(register).toBeDisabled()
  await page.getByLabel('Acuse de la declaración de IVA presentada al SRI (PDF)').setInputFiles({
    name: 'acuse-iva.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-demo'),
  })
  page.once('dialog', (dialog) => dialog.accept())
  await register.click()
  await expect.poll(() => filingBody).toEqual({
    confirmed: true, targetStatus: 'DECLARADO', externalFilingEvidenceId: 'demo-evidence',
  })
})

test('ordena proveedores por compras netas con IVA y agrupa por identificación', async ({ page }) => {
  const documents = [
    { ...demoInvoice, id: 'a', counterpartyName: 'Alfa', counterpartyIdentification: '001', total: '100.00' },
    { ...demoInvoice, id: 'b', isPreliminary: true, counterpartyName: 'Beta', counterpartyIdentification: '002', total: '90.00' },
    { ...demoInvoice, id: 'e', counterpartyName: 'Alfa', counterpartyIdentification: '001', total: '999.99', cancelledAt: '2026-01-01T12:00:00Z' },
    { ...demoInvoice, id: 'c', counterpartyName: 'ALFA', counterpartyIdentification: '001', total: '5.00' },
    { ...demoInvoice, id: 'd', counterpartyName: 'Alfa', counterpartyIdentification: '001', total: '20.25', docType: 'NOTA_CREDITO' },
  ]
  await page.route(`**/api/v1/tax/periods/${PERIOD_ID}/documents`, route => route.fulfill({ json: documents }))
  await page.reload()
  await page.getByRole('button', { name: 'Continuar' }).click()
  await navigateToSection(page, 'Tributario')
  await openMonthlyTools(page)
  const purchases = page.locator('details.tax-document-group').filter({ has: page.getByText('Compras recibidas', { exact: true }) })
  await expect(purchases.locator(':scope > summary')).toContainText('$174.75')
  await purchases.locator(':scope > summary').click()
  const suppliers = purchases.locator('details > summary')
  await expect(suppliers).toHaveCount(2)
  await expect(suppliers.nth(0)).toContainText('Beta')
  await expect(suppliers.nth(1)).toContainText('4 doc. · $84.75')
  await suppliers.nth(1).click()
  await expect(purchases.locator('article:visible')).toHaveCount(4)
  await expect(purchases.getByText('Anulado', { exact: true })).toBeVisible()
})

test('el cierre muestra el IVA parcial y lleva a los respaldos y al 104', async ({ page }) => {
  const close = page.getByRole('region', { name: 'Cierre mensual de IVA' })
  await expect(close).toContainText('Cálculo parcial de IAERP')
  await expect(close).toContainText('1 compra sin XML')
  await expect(close).toContainText('$240,63')
  await close.getByRole('button', { name: 'Ver respaldos' }).click()
  await expect(page.locator('#tax-month-documents')).toBeFocused()
  await close.getByRole('button', { name: 'Ver desglose' }).click()
  await expect(page.locator('#tax-month-totals')).toBeFocused()
  await close.getByRole('button', { name: 'Ir al 104' }).click()
  await expect(page.locator('#tax-month-form')).toBeFocused()
})

test('las acciones del 104 y las tres pestañas caben en teléfonos estrechos', async ({ page }) => {
  for (const width of [375, 390]) {
    await page.setViewportSize({ width, height: 844 })
    const targets = page.locator('.tax-section-tabs [role="tab"], #tax-month-form .panel-heading button')
    await expect(targets).toHaveCount(5)
    const clipped = await targets.evaluateAll(elements => elements.filter(element => {
      const rect = element.getBoundingClientRect()
      const panel = element.closest('.panel-heading, [role="tablist"]')!.getBoundingClientRect()
      return rect.left < Math.max(0, panel.left) - 1 || rect.right > Math.min(innerWidth, panel.right) + 1
        || element.scrollWidth > element.clientWidth + 1
    }).map(element => element.textContent))
    expect(clipped).toEqual([])
  }
})

test('al cambiar de mes vuelve a enfocar el período y distingue el crédito a favor', async ({ page }) => {
  const previousId = '44444444-4444-4444-8444-444444444444'
  await page.route(`**/api/v1/tax/periods/${previousId}/iva`, route => route.fulfill({ json: {
    ...summary, periodId: previousId, year: 2024, month: 12, status: 'DECLARADO', isPreliminary: false,
    amounts: { ...summary.amounts, saldoAPagar: '0.00', creditoAFavor: '1589.50' },
  } }))
  await page.route(`**/api/v1/tax/periods/${previousId}/documents`, route => route.fulfill({ json: [] }))
  await page.route(`**/api/v1/tax/periods/${previousId}/xml-recovery`, route => route.fulfill({ json: null }))
  await page.route(`**/api/v1/tax/periods/${previousId}/historical-tax-candidates`, route => route.fulfill({ json: [] }))
  const picker = page.locator('.tax-period-picker > summary')
  await picker.click()
  await page.getByRole('button', { name: /Diciembre/ }).click()
  await expect(picker).toBeFocused()
  await expect(picker).toContainText('Diciembre 2024')
  const close = page.getByRole('region', { name: 'Cierre mensual de IVA' })
  await expect(close).toContainText('IVA propio a favor')
  await expect(close).toContainText('$1.589,50')
  await expect(page.locator('.tax-readiness')).toContainText('IVA registrado como presentado')
  await page.getByRole('tab', { name: 'Retenciones', exact: true }).click()
  const year = page.getByRole('combobox', { name: 'Año fiscal', exact: true })
  await year.selectOption('2025')
  await page.reload()
  await page.getByRole('button', { name: 'Continuar' }).click()
  await expect(page.getByRole('tab', { name: 'Retenciones', exact: true })).toHaveAttribute('aria-selected', 'true')
  await expect(year).toHaveValue('2025')
  await page.getByRole('tab', { name: 'Declaración mensual' }).click()
  await expect(picker).toContainText('Diciembre 2024')
  await expect(close).toContainText('$1.589,50')
})
