import { expect, test, type Page } from '@playwright/test'
import { mockDashboardEndpoints } from './dashboard-mocks'
import { navigateToSection } from './navigation'

const section = 'Expedientes regulatorios'
const sample = {
  id: '44444444-4444-4444-8444-444444444444',
  authority: 'MUNICIPIO',
  obligation: 'Patente de prueba',
  year: 2026,
  periodLabel: 'REF-QA-001',
  jurisdiction: 'Quito',
  status: 'PENDING',
}

async function openCases(page: Page, writable: boolean) {
  await page.route('**/api/v1/**', route => route.fulfill({ json: [] }))
  await mockDashboardEndpoints(page)
  await page.route('**/api/v1/dev/token', route => route.fulfill({ json: { accessToken: 'demo-token' } }))
  await page.route('**/api/v1/context', route => route.fulfill({ json: {
    tenantId: '11111111-1111-4111-8111-111111111111',
    ruc: '1799999999001',
    name: 'Empresa A',
    roles: [writable ? 'owner' : 'viewer'],
    scopes: writable ? ['context:read', 'tax:read', 'tax:write'] : ['context:read', 'tax:read'],
    automationWritesEnabled: false,
    defaultPaymentTermsDays: 0,
  } }))
  await page.route('**/api/v1/tax/dashboard**', route => route.fulfill({ status: 204 }))
  await page.route('**/api/v1/regulatory/cases?**', route => route.fulfill({ json: writable ? [] : [sample] }))
  await page.route('**/api/v1/regulatory/cases/' + sample.id, route =>
    route.fulfill({ json: { ...sample, documents: [], filings: [] } }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Continuar' }).click()
  await navigateToSection(page, section)
  await expect(page.getByRole('heading', { name: section, exact: true })).toBeVisible()
}

test('el lector navega por organismo y cantón hasta el expediente sin controles de escritura', async ({ page }) => {
  await openCases(page, false)
  await expect(page.getByRole('button', { name: 'Nuevo expediente' })).toHaveCount(0)
  for (const folder of ['Municipio', 'Quito', sample.obligation, '2026']) {
    await page.getByRole('button', { name: folder, exact: true }).click()
  }
  await expect(page.getByText('REF-QA-001 · 2026')).toBeVisible()
  await page.getByRole('row').filter({ hasText: sample.periodLabel }).getByRole('button', { name: sample.obligation }).click()
  await expect(page.getByRole('heading', { name: sample.obligation, exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Adjuntar documento' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Registrar presentación' })).toHaveCount(0)
})

test('creación municipal solicita el cantón y abre el expediente que guardó el servidor', async ({ page }) => {
  await openCases(page, true)
  await page.route('**/api/v1/regulatory/cases', route => route.fulfill({ status: 201, json: sample }))
  await page.getByRole('button', { name: 'Nuevo expediente' }).click()
  await page.getByLabel('Organismo').selectOption('MUNICIPIO')
  await expect(page.getByLabel('Cantón')).toHaveAttribute('required', '')
  await page.getByLabel('Cantón').fill('Quito')
  await page.getByLabel('Obligación o trámite').fill(sample.obligation)
  await page.getByLabel('Ejercicio').fill('2026')
  await page.getByLabel('Período o referencia').fill(sample.periodLabel)
  const posted = page.waitForRequest(r => r.method() === 'POST' && new URL(r.url()).pathname.endsWith('/regulatory/cases'))
  await page.getByRole('button', { name: /Guardar/ }).click()
  const request = await posted
  expect(request.postDataJSON()).toEqual({
    authority: sample.authority, jurisdiction: 'Quito', year: 2026,
    obligation: sample.obligation, periodLabel: sample.periodLabel,
  })
  expect(request.headers()['idempotency-key']).toBeTruthy()
  await expect(page.getByRole('heading', { name: sample.obligation, exact: true })).toBeVisible()
})
