import { expect, test, type Page } from '@playwright/test'
import { mockDashboardEndpoints } from './dashboard-mocks'
import { navigateToSection } from './navigation'

/**
 * Pendiente 7 de docs/OBSERVABILIDAD_PENDIENTES.md: hoy un error fuera del
 * árbol de React (script global, promesa sin catch) o un fallo de render no
 * dejan ningún rastro con correlation ID. Verifica que `window.onerror`,
 * `unhandledrejection` y `ErrorBoundary.componentDidCatch` reporten con el
 * correlation ID de la última respuesta del backend (`src/errorReporting.ts`).
 */

const KNOWN_CORRELATION_ID = '11111111-2222-4333-8444-555555555555'

async function mockApp(page: Page) {
  // Red de seguridad: cualquier ruta de API que no esté mockeada abajo debe
  // seguir devolviendo el correlation ID conocido en vez de escapar al
  // backend real (que en CI sí está arriba y respondería con un UUID propio,
  // pisando el que este test necesita para su aserción).
  await page.route('**/api/v1/**', (route) =>
    route.fulfill({ headers: { 'X-Correlation-Id': KNOWN_CORRELATION_ID }, json: {} }),
  )
  await page.route('**/api/v1/dev/token', (route) => route.fulfill({ json: { accessToken: 'test-token' } }))
  await mockDashboardEndpoints(page)
  await page.route('**/api/v1/context', (route) =>
    route.fulfill({
      headers: { 'X-Correlation-Id': KNOWN_CORRELATION_ID },
      json: {
        tenantId: '11111111-1111-4111-8111-111111111111',
        ruc: '1799999999001',
        name: 'IAERP Demo',
        roles: ['owner'],
        scopes: ['context:read'],
        automationWritesEnabled: false,
        defaultPaymentTermsDays: 30,
      },
    }),
  )
  for (const path of ['parties', 'products', 'tax-categories', 'establishments', 'emission-points', 'invoices', 'receivables']) {
    await page.route(`**/api/v1/${path}`, (route) => route.fulfill({ json: [] }))
  }
}

async function login(page: Page) {
  await page.goto('/')
  await page.getByRole('button', { name: 'Continuar' }).click()
  const mobileMenu = page.getByRole('button', { name: 'Menú', exact: true })
  const navigation = page.getByRole('navigation', { name: 'Navegación principal' })
  await expect(mobileMenu.or(navigation)).toBeVisible()
}

function collectFrontendErrorReports(page: Page): string[] {
  const reports: string[] = []
  page.on('console', (message) => {
    if (message.type() === 'error' && message.text().includes('[frontend-error]')) {
      reports.push(message.text())
    }
  })
  return reports
}

test('reporta con el correlation ID un error no capturado de script (window.onerror)', async ({ page }) => {
  await mockApp(page)
  const reports = collectFrontendErrorReports(page)
  await login(page)

  await page.evaluate(() => {
    window.setTimeout(() => {
      throw new Error('Boom onerror')
    }, 0)
  })

  await expect.poll(() => reports.length).toBeGreaterThan(0)
  expect(reports[0]).toContain('"source":"window.onerror"')
  expect(reports[0]).toContain('"message":"La interfaz encontró un error."')
  expect(reports[0]).not.toContain('Boom onerror')
  expect(reports[0]).toContain(`"correlationId":"${KNOWN_CORRELATION_ID}"`)
})

test('reporta con el correlation ID una promesa rechazada sin manejar (unhandledrejection)', async ({ page }) => {
  await mockApp(page)
  const reports = collectFrontendErrorReports(page)
  await login(page)

  await page.evaluate(() => {
    Promise.reject(new Error('Boom rejection'))
  })

  await expect.poll(() => reports.length).toBeGreaterThan(0)
  expect(reports[0]).toContain('"source":"unhandledrejection"')
  expect(reports[0]).toContain('"message":"La interfaz encontró un error."')
  expect(reports[0]).not.toContain('Boom rejection')
  expect(reports[0]).toContain(`"correlationId":"${KNOWN_CORRELATION_ID}"`)
})

test('reporta con el correlation ID un fallo de render capturado por el ErrorBoundary', async ({ page }) => {
  await mockApp(page)
  const reports = collectFrontendErrorReports(page)

  // Simula un fallo real (chunk servido a medias, red inestable): la carga
  // diferida de Nómina falla y React resuelve el `lazy()` rechazado a través
  // del ErrorBoundary que envuelve su Suspense en App.tsx.
  await page.route('**/*', async (route) => {
    const request = route.request()
    if (request.resourceType() === 'script' && request.url().toLowerCase().includes('payroll')) {
      await route.abort('failed')
      return
    }
    await route.fallback()
  })

  await login(page)
  await navigateToSection(page, 'Nómina')

  await expect(page.getByText('No pudimos mostrar Nómina')).toBeVisible()
  await expect.poll(() => reports.length).toBeGreaterThan(0)
  expect(reports[0]).toContain('"source":"error-boundary"')
  expect(reports[0]).toContain(`"correlationId":"${KNOWN_CORRELATION_ID}"`)
})

test('sin VITE_ERROR_DSN no sale ninguna llamada a un backend de error tracking externo (pendiente 9)', async ({
  page,
  baseURL,
}) => {
  // Este servidor de pruebas arranca sin VITE_ERROR_DSN (default = desactivado,
  // ver src/errorReporting.ts). Cualquier request fuera del origen de la app o
  // de las rutas mockeadas de /api/v1 sería justo lo que Sentry.init() dispara
  // si el gate se rompiera.
  const appOrigin = new URL(baseURL ?? 'http://127.0.0.1:4173').origin
  await mockApp(page)
  const externalRequests: string[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.origin !== appOrigin) {
      externalRequests.push(request.url())
    }
  })

  await login(page)
  await page.evaluate(() => {
    window.setTimeout(() => {
      throw new Error('Boom sin DSN')
    }, 0)
  })
  await page.waitForTimeout(200)

  expect(externalRequests).toEqual([])
})

test('envía sólo metadatos permitidos, sin mensajes, stack ni datos privados', async ({ page }) => {
  await mockApp(page)
  const reports = collectFrontendErrorReports(page)
  const posted: Array<Record<string, unknown>> = []
  await page.route('**/api/v1/ops/client-errors', async (route) => {
    posted.push(route.request().postDataJSON() as Record<string, unknown>)
    await route.fulfill({ status: 202, json: { accepted: true } })
  })
  await login(page)
  await page.evaluate(() => {
    const error = new TypeError('private-token=CANARY-SECRET customer@example.test <xml>private</xml>')
    error.stack = 'https://private.example.test/?access_token=CANARY-SECRET'
    window.dispatchEvent(new ErrorEvent('error', { error, message: error.message }))
  })
  await expect.poll(() => posted.length).toBe(1)
  expect(posted[0]).toEqual({ eventId: expect.any(String), source: 'window.onerror', kind: 'TypeError', correlationId: KNOWN_CORRELATION_ID })
  expect(posted[0].eventId).toMatch(/^[0-9a-f-]{36}$/)
  expect(JSON.stringify(posted)).not.toMatch(/CANARY|private|example|stack|message/)
  expect(reports[0]).not.toMatch(/CANARY|private|example|stack/)
})

test('un error al enviar el reporte no crea un bucle y limita una ráfaga', async ({ page }) => {
  await mockApp(page)
  let posts = 0
  await page.route('**/api/v1/ops/client-errors', route => {
    posts += 1
    return route.abort('failed')
  })
  await login(page)
  await page.evaluate(() => {
    for (let index = 0; index < 25; index += 1) {
      window.dispatchEvent(new ErrorEvent('error', { error: new Error(`Synthetic ${index}`) }))
    }
  })
  await expect.poll(() => posts).toBe(10)
  await page.waitForTimeout(300)
  expect(posts).toBe(10)
})

test('omite una correlación no válida y nunca serializa un motivo no Error', async ({ page }) => {
  await mockApp(page)
  await page.route('**/api/v1/context', route => route.fulfill({ headers: { 'X-Correlation-Id': 'private@example.test' }, json: { tenantId: '11111111-1111-4111-8111-111111111111', ruc: '1799999999001', name: 'IAERP Demo', roles: ['owner'], scopes: ['context:read'], automationWritesEnabled: false, defaultPaymentTermsDays: 30 } }))
  const posted: Array<Record<string, unknown>> = []
  await page.route('**/api/v1/ops/client-errors', route => {
    posted.push(route.request().postDataJSON() as Record<string, unknown>)
    return route.fulfill({ status: 202, json: { accepted: true } })
  })
  await login(page)
  // Exercise the real reporter with an object whose string conversion throws.
  await page.evaluate(async () => {
    // @ts-expect-error Vite serves the source module for this development test.
    const api = await import('/src/api.ts')
    const value = { toString() { throw new Error('CANARY-NO-SERIALIZE') } }
    // @ts-expect-error Vite serves the source module for this development test.
    const { reportFrontendError } = await import('/src/errorReporting.ts')
    await api.apiRequest('test-token', '/context')
    reportFrontendError(value, 'unhandledrejection')
  })
  await expect.poll(() => posted.length).toBe(1)
  expect(posted[0].kind).toBe('UnknownError')
  expect(posted[0].correlationId).toBeNull()
  expect(JSON.stringify(posted)).not.toContain('CANARY')
})
