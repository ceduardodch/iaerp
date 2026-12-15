import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import { annualTaxFixture } from './tax-annual-fixtures'
import { navigateToSection } from './navigation'

async function setup(page: Page) {
  await page.clock.setFixedTime(new Date('2026-12-02T15:00:00Z'))
  await page.route('**/api/v1/**', route => route.fulfill({ json: [] }))
  await page.route('**/api/v1/tax/dashboard**', route => route.fulfill({ status: 204 }))
  await page.route('**/api/v1/dev/token', route => route.fulfill({ json: { accessToken: 'synthetic-token' } }))
  await page.route('**/api/v1/context', route => route.fulfill({ json: { tenantId: '11111111-1111-4111-8111-111111111111', name: 'Empresa sintética', roles: ['owner'], scopes: ['context:read', 'tax:read', 'tax:write'], automationWritesEnabled: false } }))
  await page.route('**/api/v1/tax/annual-summary?**', route => route.fulfill({ json: annualTaxFixture(Number(new URL(route.request().url()).searchParams.get('year'))) }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Continuar', exact: true }).click()
  await navigateToSection(page, 'Tributario')
}

test('Resumen anual abre primero con104 vigente, 12meses, diferencias y subtotal de cobertura', async ({ page }, testInfo) => {
  await setup(page)
  await expect(page.getByRole('tab', { name: 'Resumen anual', exact: true })).toHaveAttribute('aria-selected', 'true')
  await expect(page.getByRole('combobox', { name: 'Año fiscal', exact: true })).toHaveValue('2026')
  const table = page.getByLabel('Declaraciones mensuales de 2026', { exact: true })
  await expect(table.locator('tbody tr')).toHaveCount(12)
  const comparable = page.getByLabel('Bases comparables del 104')
  await expect(comparable).toContainText('$1.000,00')
  await expect(comparable).toContainText('$300,00')
  await expect(comparable).toContainText('$700,00')
  const january = table.locator('tbody tr').filter({ hasText: 'Enero' })
  await expect(january).toContainText('Presentado · v2')
  await expect(january).toContainText('$1.000,00')
  await expect(january).toContainText('IAERP $900,00')
  await expect(january).toContainText('Diferencia $100,00')
  await expect(january.getByRole('link', { name: 'Ver expediente' })).toHaveAttribute('href', '?expediente=44444444-4444-4444-8444-444444444444')
  await expect(table.locator('tbody tr').filter({ hasText: 'Febrero' })).toContainText('$0,00')
  const march = table.locator('tbody tr').filter({ hasText: 'Marzo' })
  await expect(march).toContainText('Sin presentación registrada')
  await expect(march).not.toContainText('$0,00')
  await expect(table.locator('tfoot')).toContainText('2/12 meses · subtotal conocido')
  await expect(table.locator('tfoot')).toContainText('$700,00')
  await expect(page.getByRole('button', { name: 'Generar ATS', exact: true })).toBeHidden()
  await page.screenshot({ path: testInfo.outputPath('iaerp-tax-summary.png'), fullPage: true })
  expect((await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()).violations).toEqual([])
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1)
})

test('Las pestañas aíslan contenido y se recorren con teclado sin perder el año', async ({ page }) => {
  await setup(page)
  await page.getByRole('combobox', { name: 'Año fiscal', exact: true }).selectOption('2025')
  await expect(page.getByLabel('Declaraciones mensuales de 2025', { exact: true })).toBeVisible()
  await page.getByRole('tab', { name: 'Resumen anual', exact: true }).focus()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('tab', { name: 'Declaración mensual', exact: true })).toBeFocused()
  await expect(page.getByLabel('Declaraciones mensuales de 2025', { exact: true })).toBeHidden()
  const disclosure = page.locator('.tax-upload-disclosure')
  await expect(disclosure).not.toHaveAttribute('open')
  await disclosure.locator('summary').focus()
  await page.keyboard.press('Enter')
  await expect(page.getByLabel('Archivos del mes (XML, TXT o ZIP · hasta 50)', { exact: true })).toBeVisible()
  await page.getByRole('tab', { name: 'Retenciones', exact: true }).click()
  await expect(page.getByRole('combobox', { name: 'Año fiscal', exact: true })).toHaveValue('2025')
  await expect(page.getByLabel('Archivos del mes (XML, TXT o ZIP · hasta 50)', { exact: true })).toBeHidden()
})

test('Resumen503 no inventa valores y permite reintentar', async ({ page }) => {
  await setup(page)
  let fail = true
  await page.route('**/api/v1/tax/dashboard**', route => route.fulfill({ status: 503, json: { detail: 'Control no disponible' } }))
  const filedAlert = page.locator('.tax-filed-panel').getByRole('alert')
  const controlAlert = page.getByRole('region', { name: 'Resultado documental de IAERP' }).getByRole('alert')
  await page.route('**/api/v1/tax/annual-summary?year=2024', route => fail ? route.fulfill({ status: 503, json: { detail: 'Resumen no disponible' } }) : route.fulfill({ json: annualTaxFixture(2024) }))
  await page.getByRole('combobox', { name: 'Año fiscal', exact: true }).selectOption('2024')
  await expect(filedAlert).toContainText('Resumen no disponible')
  await expect(controlAlert).toContainText('No se pudo calcular el resultado anual')
  await expect(page.getByLabel('Declaraciones mensuales de 2024', { exact: true })).toHaveCount(0)
  fail = false
  await page.getByRole('button', { name: 'Volver a cargar el resumen' }).click()
  await expect(filedAlert).toContainText('mapeo de casilleros no está verificado')
  await expect(controlAlert).toBeVisible()
})

test('Cambiar ejercicio descarta una respuesta tardía y mantiene sólo el año seleccionado', async ({ page }) => {
  await setup(page)
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  let started = false; let finished = false
  await page.route('**/api/v1/tax/annual-summary?year=2027', async route => {
    started = true; await gate
    await route.fulfill({ json: annualTaxFixture(2027) }).catch(() => {})
    finished = true
  })
  await page.getByRole('combobox', { name: 'Año fiscal', exact: true }).selectOption('2027')
  await expect.poll(() => started).toBe(true)
  await page.getByRole('combobox', { name: 'Año fiscal', exact: true }).selectOption('2025')
  release()
  await expect.poll(() => finished).toBe(true)
  await expect(page.getByLabel('Declaraciones mensuales de 2025', { exact: true })).toBeVisible()
  await expect(page.getByLabel('Declaraciones mensuales de 2027', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('combobox', { name: 'Año fiscal', exact: true })).toHaveValue('2025')
})

test('el resumen compara los mismos meses, admite decimales de relleno y no rellena faltantes', async ({ page }) => {
  await setup(page)
  const fixture = annualTaxFixture(2025)
  fixture.months[0]!.declared.salesBase = '100.000'
  fixture.months[1]!.declared.salesBase = '750.00'
  fixture.months[1]!.declared.purchasesUntaxedBase = null
  await page.route('**/api/v1/tax/annual-summary?year=2025', route => route.fulfill({ json: fixture }))
  await page.getByRole('combobox', { name: 'Año fiscal', exact: true }).selectOption('2025')
  await expect(page.getByText(/Subtotal · 1\/12 meses/)).toBeVisible()
  const totals = page.getByLabel('Bases comparables del 104')
  await expect(totals).toContainText('$100,00')
  await expect(totals).toContainText('$-200,00')
  await expect(totals).not.toContainText('$850,00')
})
