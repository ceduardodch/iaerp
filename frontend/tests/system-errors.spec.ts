import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'

import { mockDashboardEndpoints } from './dashboard-mocks'
import { logout, navigateToSection } from './navigation'

const firstTenant = '11111111-1111-4111-8111-111111111111'
const secondTenant = '22222222-2222-4222-8222-222222222222'
const correlationId = '11111111-2222-4333-8444-555555555555'
function errorRow(message = 'No se pudo completar la operación.') {
  return { id: '33333333-3333-4333-8333-333333333333', source: 'API', level: 'ERROR', code: 'API_INTERNAL_ERROR', message, errorType: 'RuntimeError', correlationId, occurredAt: '2026-12-08T14:30:00Z', requestMethod: 'POST', route: '/api/v1/documents/{document_id}', statusCode: 500, attempts: null }
}
async function mockApp(page: Page, canRead = true) {
  const state = { tenant: firstTenant, requests: [] as URL[], scopes: canRead ? ['context:read', 'operations:read'] : ['context:read'], failList: false, failExport: false, truncated: false }
  await page.route('**/api/v1/**', route => route.fulfill({ json: {} }))
  await page.route('**/api/v1/dev/token', route => route.fulfill({ json: { accessToken: `token-${state.tenant}` } }))
  await mockDashboardEndpoints(page)
  await page.route('**/api/v1/context', route => route.fulfill({ json: { tenantId: state.tenant, ruc: '1799999999001', name: state.tenant === firstTenant ? 'Empresa Uno' : 'Empresa Dos', roles: ['owner'], scopes: state.scopes, automationWritesEnabled: false, defaultPaymentTermsDays: 30 } }))
  for (const path of ['parties', 'products', 'tax-categories', 'establishments', 'emission-points', 'invoices', 'receivables']) {
    await page.route(`**/api/v1/${path}`, route => route.fulfill({ json: [] }))
  }
  await page.route('**/api/v1/ops/errors?**', route => {
    const url = new URL(route.request().url())
    state.requests.push(url)
    if (state.failList) return route.fulfill({ status: 503, json: { detail: 'sensitive internal message' } })
    const message = state.tenant === firstTenant ? 'Error exclusivo de Empresa Uno.' : 'Error exclusivo de Empresa Dos.'
    return route.fulfill({ json: { items: url.searchParams.get('source') === 'FRONTEND' ? [] : [errorRow(message)], hasMore: url.searchParams.get('offset') === '0' } })
  })
  await page.route('**/api/v1/ops/errors/export?**', route => {
    state.requests.push(new URL(route.request().url()))
    if (state.failExport) return route.fulfill({ status: 403, json: { detail: 'Forbidden' } })
    return route.fulfill({ json: { schemaVersion: 1, generatedAt: '2026-12-08T16:00:00Z', from: '2026-12-01T05:00:00Z', to: '2026-12-09T04:59:59.999Z', items: [errorRow()], truncated: state.truncated, limit: 5000 } })
  })
  return state
}
async function login(page: Page) {
  await page.goto('/')
  await page.getByRole('button', { name: 'Continuar', exact: true }).click()
  await navigateToSection(page, 'Errores')
  await expect(page.getByRole('heading', { name: 'Errores del sistema' })).toBeVisible()
}

test('consulta, filtra y pagina el historial con fechas de Ecuador', async ({ page }) => {
  const state = await mockApp(page)
  await login(page)
  await expect(page.getByText('Error exclusivo de Empresa Uno.', { exact: true })).toBeVisible()
  await expect(page.getByText(correlationId, { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Siguiente', exact: true }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Página 2' })).toBeVisible()
  expect(state.requests.at(-1)?.searchParams.get('offset')).toBe('50')
  await page.getByLabel('Desde', { exact: true }).fill('2026-12-01')
  await page.getByLabel('Hasta', { exact: true }).fill('2026-12-08')
  await expect.poll(() => state.requests.at(-1)?.searchParams.get('until')).toBe('2026-12-08T23:59:59.999-05:00')
  expect(state.requests.at(-1)?.searchParams.get('since')).toBe('2026-12-01T00:00:00-05:00')
  expect(state.requests.at(-1)?.searchParams.get('offset')).toBe('0')
  await page.getByRole('combobox', { name: 'Origen', exact: true }).selectOption('FRONTEND')
  await expect(page.getByRole('heading', { name: 'Sin errores en este rango' })).toBeVisible()
  expect(state.requests.at(-1)?.searchParams.get('source')).toBe('FRONTEND')
})

test('descarga un JSON completo del filtro y avisa si alcanza el límite', async ({ page }) => {
  const state = await mockApp(page)
  state.truncated = true
  await login(page)
  await page.getByRole('combobox', { name: 'Origen', exact: true }).selectOption('API')
  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Descargar JSON' }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toBe('iaerp-errores.json')
  const path = await download.path()
  expect(path).not.toBeNull()
  const contents = JSON.parse(await readFile(path!, 'utf8'))
  expect(contents.schemaVersion).toBe(1)
  expect(contents.items[0].correlationId).toBe(correlationId)
  expect(contents.truncated).toBe(true)
  expect(state.requests.at(-1)?.pathname).toBe('/api/v1/ops/errors/export')
  expect(state.requests.at(-1)?.searchParams.get('source')).toBe('API')
  expect(state.requests.at(-1)?.searchParams.has('offset')).toBe(false)
  await expect(page.getByRole('status').filter({ hasText: 'El archivo alcanzó el límite de 5000' })).toBeVisible()
})

test('muestra falta de permiso sin consultar ni ofrecer una descarga', async ({ page }) => {
  const state = await mockApp(page, false)
  await login(page)
  await expect(page.getByRole('heading', { name: 'Sin permiso para consultar errores' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Descargar JSON' })).toHaveCount(0)
  expect(state.requests).toHaveLength(0)
})

test('muestra fallos de consulta y descarga sin presentarlos como un historial vacío', async ({ page }) => {
  const state = await mockApp(page)
  state.failList = true
  state.failExport = true
  await login(page)
  await expect(page.getByRole('heading', { name: 'No se pudo consultar el historial' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Sin errores en este rango' })).toHaveCount(0)
  await expect(page.getByText('sensitive internal message')).toHaveCount(0)
  await page.getByRole('button', { name: 'Descargar JSON' }).click()
  await expect(page.getByRole('alert')).toContainText('No se pudo descargar el archivo')
  state.failList = false
  await page.getByRole('button', { name: 'Reintentar', exact: true }).click()
  await expect(page.getByText('Error exclusivo de Empresa Uno.', { exact: true })).toBeVisible()
})

test('rechaza un rango inválido sin consultar ni descargar', async ({ page }) => {
  const state = await mockApp(page)
  await login(page)
  await expect(page.getByText('Error exclusivo de Empresa Uno.', { exact: true })).toBeVisible()
  const before = state.requests.length
  await page.getByLabel('Desde', { exact: true }).fill('2027-01-01')
  await expect(page.getByRole('alert')).toContainText('rango de fechas válido')
  await expect(page.getByRole('button', { name: 'Descargar JSON' })).toBeDisabled()
  expect(state.requests).toHaveLength(before)
})

test('cerrar sesión y entrar a otra empresa elimina el historial anterior', async ({ page }) => {
  const state = await mockApp(page)
  await login(page)
  await expect(page.getByText('Error exclusivo de Empresa Uno.', { exact: true })).toBeVisible()
  await logout(page)
  state.tenant = secondTenant
  await page.getByRole('button', { name: 'Continuar', exact: true }).click()
  await navigateToSection(page, 'Errores')
  await expect(page.getByText('Error exclusivo de Empresa Dos.', { exact: true })).toBeVisible()
  await expect(page.getByText('Error exclusivo de Empresa Uno.', { exact: true })).toHaveCount(0)
  await expect(page.locator('.app-session')).toContainText('Empresa Dos')
})

test('el historial admite teclado y cumple axe sin excepciones', async ({ page }) => {
  await mockApp(page)
  await login(page)
  await expect(page.getByText('Error exclusivo de Empresa Uno.', { exact: true })).toBeVisible()
  await page.getByRole('combobox', { name: 'Origen', exact: true }).focus()
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Actualizar', exact: true })).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Descargar JSON', exact: true })).toBeFocused()
  const result = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
  expect(result.violations).toEqual([])
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)
  expect(overflow).toBe(false)
})
