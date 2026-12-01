import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import type { IntegrationStatus } from '../src/api'
import { mockDashboardEndpoints } from './dashboard-mocks'
import { navigateToSection } from './navigation'

const connectedStatus: IntegrationStatus = {
  googleConnected: false,
  googleEmail: null,
  googleConfigurationAvailable: true,
  microsoftConnected: true,
  microsoftEmail: 'ventas@empresa.example',
  microsoftConfigurationAvailable: true,
  microsoftLastSyncAt: '2026-12-01T15:00:00Z',
  emailProvider: 'MICROSOFT',
  whatsappConnected: false,
  whatsappMetaConnected: false,
  whatsappEvolutionConnected: false,
  evolutionConfigurationAvailable: false,
  whatsappCrmProvider: 'META',
  whatsappCollectionsProvider: 'META',
}

type MailboxOptions = {
  status?: Partial<IntegrationStatus>
  canWrite?: boolean
  authorizationError?: string
  disconnectError?: string
  syncError?: string
  syncIncidents?: string[]
  syncHasMore?: boolean
  integrationsError?: boolean
}

async function mockMailbox(page: Page, options: MailboxOptions = {}) {
  let status = { ...connectedStatus, ...options.status }
  const requests = { microsoftAuthorizations: 0, googleAuthorizations: 0, syncs: 0, disconnects: 0, keys: [] as string[] }
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname.replace('/api/v1', '')
    if (path === '/dev/token') return route.fulfill({ json: { accessToken: 'test-token' } })
    if (path === '/context') return route.fulfill({ json: {
      tenantId: '11111111-1111-4111-8111-111111111111',
      ruc: '1799999999001', name: 'Empresa Demo', roles: ['owner'],
      scopes: ['context:read', 'organization:read', 'organization:write', 'communications:read', ...(options.canWrite === false ? [] : ['communications:write'])],
      automationWritesEnabled: false, defaultPaymentTermsDays: 0,
    } })
    if (path === '/crm/integrations') return options.integrationsError
      ? route.fulfill({ status: 503, json: { detail: 'No se pudo consultar la conexión de correo.' } })
      : route.fulfill({ json: status })
    if (path === '/crm/integrations/microsoft/authorize') {
      requests.microsoftAuthorizations += 1
      if (options.authorizationError) return route.fulfill({ status: 422, json: { detail: options.authorizationError } })
      status = { ...connectedStatus }
      return route.fulfill({ json: { authorizationUrl: `${new URL(request.url()).origin}/?integration=microsoft-connected#empresa` } })
    }
    if (path === '/crm/integrations/google/authorize') {
      requests.googleAuthorizations += 1
      return route.fulfill({ status: 422, json: { detail: 'No se debe cambiar a Google durante esta prueba.' } })
    }
    if (path === '/crm/integrations/microsoft' && request.method() === 'DELETE') {
      requests.disconnects += 1
      requests.keys.push(request.headers()['idempotency-key'] ?? '')
      if (options.disconnectError) return route.fulfill({ status: 503, json: { detail: options.disconnectError } })
      status = { ...status, microsoftConnected: false, microsoftEmail: null, microsoftLastSyncAt: null, emailProvider: null }
      return route.fulfill({ json: status })
    }
    if (path === '/crm/email/sync/now') {
      requests.syncs += 1
      requests.keys.push(request.headers()['idempotency-key'] ?? '')
      if (options.syncError) return route.fulfill({ status: 422, json: { detail: options.syncError } })
      status = { ...status, microsoftLastSyncAt: '2026-12-01T16:00:00Z' }
      return route.fulfill({ json: { messagesProcessed: 3, activitiesCreated: 2, leadsMatched: 1, errors: options.syncIncidents ?? [], hasMore: options.syncHasMore ?? false, lastSyncAt: status.microsoftLastSyncAt } })
    }
    if (path === '/organization/fiscal-settings') return route.fulfill({ json: {
      sriEnvironment: '1', certificateConfigured: false, sriPortalConfigured: false,
      certificateExpiresAt: null, certificateSubject: null, sriPortalRuc: null,
    } })
    if (path === '/organization/invoice-email-template') return route.fulfill({ json: { subject: 'Factura', body: 'Adjuntamos su factura.', fromAddress: null, fromName: null } })
    if (path === '/crm/integrations/meta-ads') return route.fulfill({ json: { connected: false } })
    if (path === '/crm/campaigns/policy') return route.fulfill({ json: { activationEnabled: false, dailyBudgetLimit: '0.00', activeDailyBudget: '0.00' } })
    return route.fulfill({ json: [] })
  })
  await mockDashboardEndpoints(page)
  return requests
}

async function openMailbox(page: Page, callback = false) {
  await page.goto(callback ? '/?integration=microsoft-connected#empresa' : '/')
  await page.getByRole('button', { name: 'Continuar', exact: true }).click()
  if (!callback) {
    await navigateToSection(page, 'Empresa')
    await page.getByRole('button', { name: 'Canales e integraciones', exact: true }).click()
  }
  const panel = page.locator('.erp-panel').filter({ has: page.getByRole('heading', { name: 'Microsoft 365', exact: true }) })
  await expect(panel).toBeVisible()
  return panel
}

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
})

test('Microsoft 365 muestra cuenta, proveedor y controles accesibles en Empresa', async ({ page }, testInfo) => {
  await mockMailbox(page)
  const panel = await openMailbox(page)
  await expect(panel.getByText('Activo para correo')).toBeVisible()
  await expect(panel.getByText('ventas@empresa.example', { exact: true })).toBeVisible()
  await expect(panel.getByText('Última revisión:', { exact: false })).toContainText('10:00')
  const reconnect = panel.getByRole('button', { name: 'Reconectar Microsoft 365', exact: true })
  await reconnect.focus()
  await page.keyboard.press('Tab')
  await expect(panel.getByRole('button', { name: 'Revisar respuestas', exact: true })).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(panel.getByRole('button', { name: 'Desconectar Microsoft 365', exact: true })).toBeFocused()
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
  await testInfo.attach('microsoft365-axe.json', { body: JSON.stringify(results, null, 2), contentType: 'application/json' })
  expect(results.violations).toEqual([])
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1)
  await panel.evaluate((element) => element.scrollIntoView({ block: 'start' }))
  await page.evaluate(() => window.scrollBy(0, -120))
  await testInfo.attach('microsoft365-panel.png', { body: await panel.screenshot(), contentType: 'image/png' })
})

test('conectar Microsoft reemplaza Google y regresa al panel de conexiones', async ({ page }) => {
  await page.addInitScript(() => {
    const fetch = window.fetch.bind(window)
    window.fetch = (input, init) => {
      const url = new URL(input instanceof Request ? input.url : String(input), location.href)
      if (url.pathname === '/api/v1/crm/integrations/microsoft/authorize') {
        // Observe the actual request without changing the browser transport.
        sessionStorage.setItem('qa.microsoft-oauth.credentials', new Request(input, init).credentials)
      }
      return fetch(input, init)
    }
  })
  const requests = await mockMailbox(page, { status: { microsoftConnected: false, microsoftEmail: null, microsoftLastSyncAt: null, emailProvider: 'GOOGLE', googleConnected: true, googleEmail: 'ventas@empresa.example' } })
  const panel = await openMailbox(page)
  await panel.getByRole('button', { name: 'Conectar Microsoft 365', exact: true }).click()
  await expect(page).toHaveURL(/integration=microsoft-connected/)
  await expect(page.getByRole('heading', { name: 'Microsoft 365', exact: true })).toBeVisible()
  await expect(panel.getByRole('button', { name: 'Reconectar Microsoft 365', exact: true })).toBeVisible()
  const google = page.locator('.erp-panel').filter({ has: page.getByRole('heading', { name: 'Google Workspace', exact: true }) })
  await expect(google.getByText('Sin conectar')).toBeVisible()
  expect(requests.microsoftAuthorizations).toBe(1)
  expect(requests.googleAuthorizations).toBe(0)
  expect(await page.evaluate(() => sessionStorage.getItem('qa.microsoft-oauth.credentials'))).toBe('include')
})

test('configuración pendiente explica el bloqueo sin mostrar variables técnicas', async ({ page }) => {
  const requests = await mockMailbox(page, { status: { microsoftConnected: false, microsoftEmail: null, microsoftConfigurationAvailable: false, emailProvider: null } })
  const panel = await openMailbox(page)
  await expect(panel.getByRole('button', { name: 'Conectar Microsoft 365', exact: true })).toBeDisabled()
  await expect(panel).toContainText('Pide al administrador que la configure.')
  await expect(panel).not.toContainText('CLIENT_SECRET')
  await expect(panel).not.toContainText('Coolify')
  expect(requests.microsoftAuthorizations).toBe(0)
})

test('revisar respuestas muestra resultado y conserva el proveedor Microsoft', async ({ page }) => {
  const requests = await mockMailbox(page, { syncIncidents: ['Una conversación requiere revisión.'] })
  const panel = await openMailbox(page)
  await panel.getByRole('button', { name: 'Revisar respuestas', exact: true }).click()
  await expect(panel.getByRole('status')).toContainText('Conversaciones revisadas: 3. Actividades nuevas: 2.')
  await expect(panel.getByRole('status')).toContainText('Una conversación requiere revisión.')
  await expect(panel.getByText('Última revisión:', { exact: false })).toContainText('11:00')
  expect(requests.syncs).toBe(1)
  expect(requests.keys.every((key) => key.length >= 16)).toBe(true)
  expect(requests.googleAuthorizations).toBe(0)
})

test('un error de Microsoft pide reconexión sin pasar a Google', async ({ page }) => {
  const requests = await mockMailbox(page, { authorizationError: 'Reconecta Microsoft 365 para continuar.', syncError: 'Reconecta Microsoft 365 para revisar respuestas.' })
  const panel = await openMailbox(page)
  await panel.getByRole('button', { name: 'Revisar respuestas', exact: true }).click()
  await expect(panel.getByRole('alert')).toContainText('Reconecta Microsoft 365 para revisar respuestas.')
  await panel.getByRole('button', { name: 'Reconectar Microsoft 365', exact: true }).click()
  await expect(panel.getByRole('alert').filter({ hasText: 'Reconecta Microsoft 365 para continuar.' })).toBeVisible()
  await expect(panel.getByText('Activo para correo')).toBeVisible()
  expect(requests.microsoftAuthorizations).toBe(1)
  expect(requests.googleAuthorizations).toBe(0)
})

test('cancelar desconexión conserva la cuenta; confirmar la desconecta con clave y restaura foco', async ({ page }) => {
  const requests = await mockMailbox(page)
  const panel = await openMailbox(page)
  const disconnect = panel.getByRole('button', { name: 'Desconectar Microsoft 365', exact: true })
  await disconnect.click()
  const dialog = page.getByRole('dialog', { name: 'Desconectar Microsoft 365', exact: true })
  await expect(dialog).toContainText('Google no se activa')
  await dialog.getByRole('button', { name: 'Cancelar', exact: true }).click()
  await expect(disconnect).toBeFocused()
  expect(requests.disconnects).toBe(0)
  await disconnect.click()
  await dialog.getByRole('button', { name: 'Desconectar', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect(panel.getByText('Sin conectar')).toBeVisible()
  await expect(panel.getByRole('button', { name: 'Conectar Microsoft 365', exact: true })).toBeFocused()
  expect(requests.disconnects).toBe(1)
  expect(requests.keys[0].length).toBeGreaterThanOrEqual(16)
  expect(requests.googleAuthorizations).toBe(0)
})

test('fallo al desconectar se anuncia dentro del diálogo y mantiene la cuenta', async ({ page }) => {
  await mockMailbox(page, { disconnectError: 'No se pudo desconectar. Intenta de nuevo.' })
  const panel = await openMailbox(page)
  await panel.getByRole('button', { name: 'Desconectar Microsoft 365', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Desconectar Microsoft 365', exact: true })
  await dialog.getByRole('button', { name: 'Desconectar', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('No se pudo desconectar.')
  await dialog.getByRole('button', { name: 'Cancelar', exact: true }).click()
  await expect(panel.getByText('Activo para correo')).toBeVisible()
})

test('consulta sin permiso de escritura muestra estado sin acciones de correo', async ({ page }) => {
  await mockMailbox(page, { canWrite: false })
  const panel = await openMailbox(page, true)
  await expect(panel.getByText('ventas@empresa.example', { exact: true })).toBeVisible()
  await expect(panel.getByRole('button')).toHaveCount(0)
  await expect(panel).toContainText('Necesitas permiso')
})


test('el diálogo conserva el foco con Tab y Escape devuelve el foco al origen', async ({ page }) => {
  const requests = await mockMailbox(page)
  const panel = await openMailbox(page)
  const disconnect = panel.getByRole('button', { name: 'Desconectar Microsoft 365', exact: true })
  await disconnect.click()
  const dialog = page.getByRole('dialog', { name: 'Desconectar Microsoft 365', exact: true })
  const close = dialog.getByRole('button', { name: 'Cerrar ventana', exact: true })
  await expect(close).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(dialog.getByRole('button', { name: 'Desconectar', exact: true })).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(close).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(disconnect).toBeFocused()
  expect(requests.disconnects).toBe(0)
})

test('un fallo al consultar conexiones no presenta una cuenta desconectada como dato cierto', async ({ page }) => {
  await mockMailbox(page, { integrationsError: true })
  const panel = await openMailbox(page)
  await expect(panel.getByRole('alert')).toContainText('No se pudo consultar la conexión de correo.')
  await expect(panel.getByText('Sin conectar', { exact: true })).toHaveCount(0)
  await expect(panel.getByRole('button', { name: 'Conectar Microsoft 365', exact: true })).toBeDisabled()
})


test('un buzón con más lotes explica cómo seguir revisando respuestas', async ({ page }) => {
  const requests = await mockMailbox(page, { syncHasMore: true })
  const panel = await openMailbox(page)
  await panel.getByRole('button', { name: 'Revisar respuestas', exact: true }).click()
  await expect(panel.getByRole('status')).toContainText('Hay más correos pendientes. Pulsa Revisar respuestas para continuar.')
  await panel.getByRole('button', { name: 'Revisar respuestas', exact: true }).click()
  await expect.poll(() => requests.syncs).toBe(2)
  expect(requests.googleAuthorizations).toBe(0)
})
