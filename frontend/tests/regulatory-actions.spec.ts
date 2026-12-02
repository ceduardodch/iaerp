import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import { mockDashboardEndpoints } from './dashboard-mocks'
import { navigateToSection } from './navigation'

const entry = { id: '44444444-4444-4444-8444-444444444444', authority: 'SRI', obligation: 'IVA', year: 2026, periodLabel: '2026-01', jurisdiction: null, status: 'PENDING' }
async function setup(page: Page, writable = true) {
  await page.route('**/api/v1/**', route => route.fulfill({ json: [] }))
  await mockDashboardEndpoints(page)
  await page.route('**/api/v1/tax/dashboard**', route => route.fulfill({ status: 204 }))
  await page.route('**/api/v1/dev/token', route => route.fulfill({ json: { accessToken: 'synthetic-token' } }))
  await page.route('**/api/v1/context', route => route.fulfill({ json: { tenantId: '11111111-1111-4111-8111-111111111111', name: 'Empresa sintética', roles: [writable ? 'owner' : 'viewer'], scopes: ['context:read', 'tax:read', ...(writable ? ['tax:write'] : [])], automationWritesEnabled: false } }))
  await page.route('**/api/v1/regulatory/names', route => route.fulfill({ json: { folders: [], cases: [], documents: [] } }))
  await page.route('**/api/v1/regulatory/cases?**', route => route.fulfill({ json: [entry] }))
  await page.route('**/api/v1/regulatory/cases/' + entry.id, route => route.fulfill({ json: { ...entry, documents: [], filings: [] } }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Continuar', exact: true }).click()
  await navigateToSection(page, 'Expedientes regulatorios')
}
async function openEntry(page: Page) {
  for (const name of ['SRI', 'IVA', '2026']) await page.getByRole('button', { name, exact: true }).click()
  await page.getByRole('button', { name: entry.periodLabel, exact: true }).click()
}
const pdf = (name: string) => ({ name, mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4\nSynthetic fixture\n%%EOF') })

test('Carga múltiple muestra resultados por archivo y reintenta sólo fallidos con su misma clave', async ({ page }, testInfo) => {
  await setup(page)
  const requests: Array<{ key: string; filename: string }> = []
  let failing = true
  await page.route('**/api/v1/regulatory/cases/' + entry.id + '/documents', async route => {
    const body = route.request().postDataBuffer()!.toString()
    const filename = body.includes('declaracion.pdf') ? 'declaracion.pdf' : 'acuse.pdf'
    requests.push({ key: route.request().headers()['idempotency-key'], filename })
    if (filename === 'acuse.pdf' && failing) return route.fulfill({ status: 503, json: { detail: 'Archivo temporalmente no disponible' } })
    await route.fulfill({ status: 201, json: { id: filename, evidenceId: filename, filename, role: 'DECLARATION', identityStatus: 'MATCHED', sha256: 'a'.repeat(64) } })
  })
  await openEntry(page)
  await page.getByRole('button', { name: 'Adjuntar documento' }).click()
  await page.getByLabel('Archivos PDF', { exact: true }).setInputFiles([pdf('declaracion.pdf'), pdf('acuse.pdf')])
  await page.getByLabel('Tipo de documento para acuse.pdf', { exact: true }).selectOption('RECEIPT')
  await page.getByRole('button', { name: 'Guardar archivos', exact: true }).click()
  await expect(page.getByText('1 de 2 archivos guardados', { exact: true })).toBeVisible()
  await expect(page.getByRole('alert')).toContainText('Archivo temporalmente no disponible')
  await expect(page.getByLabel('Tipo de documento para acuse.pdf', { exact: true })).toBeDisabled()
  await page.evaluate(() => { (document.activeElement as HTMLElement | null)?.blur(); window.scrollTo(0, 0) })
  await page.screenshot({ path: `/private/tmp/iaerp-regulatory-upload-${testInfo.project.name}.png`, fullPage: true })
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  failing = false
  await page.getByRole('button', { name: 'Reintentar pendientes', exact: true }).click()
  await expect(page.getByText('2 de 2 archivos guardados', { exact: true })).toBeVisible()
  expect(requests.map(item => item.filename)).toEqual(['declaracion.pdf', 'acuse.pdf', 'acuse.pdf'])
  expect(requests[1].key).toBe(requests[2].key)
  expect(requests[0].key).not.toBe(requests[1].key)
  await expect(page.getByRole('button', { name: 'Volver a documentos', exact: true })).toBeVisible()
})

test('Salir del expediente durante la carga detiene los archivos pendientes', async ({ page }) => {
  await setup(page)
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  let posts = 0; let finished = false
  await page.route('**/api/v1/regulatory/cases/' + entry.id + '/documents', async route => {
    posts += 1; await gate
    await route.fulfill({ status: 201, json: { id: 'applied-original' } }).catch(() => {})
    finished = true
  })
  await openEntry(page)
  await page.getByRole('button', { name: 'Adjuntar documento' }).click()
  await page.getByLabel('Archivos PDF', { exact: true }).setInputFiles([pdf('primero.pdf'), pdf('pendiente.pdf')])
  await page.getByRole('button', { name: 'Guardar archivos', exact: true }).click()
  await expect.poll(() => posts).toBe(1)
  await navigateToSection(page, 'Tributario')
  release()
  await expect.poll(() => finished).toBe(true)
  await expect(page.getByRole('heading', { name: 'Tributario', exact: true })).toBeVisible()
  expect(posts).toBe(1)
  await expect(page.getByText('2 de 2 archivos guardados', { exact: true })).toHaveCount(0)
})

test('Carga múltiple rechaza lotes sin límite antes de enviar archivos', async ({ page }) => {
  await setup(page)
  await openEntry(page)
  await page.getByRole('button', { name: 'Adjuntar documento' }).click()
  await page.getByLabel('Archivos PDF', { exact: true }).setInputFiles(Array.from({ length: 21 }, (_, index) => pdf(`archivo-${index}.pdf`)))
  await expect(page.getByRole('alert')).toContainText('hasta 20 PDF')
  await expect(page.getByRole('button', { name: 'Guardar archivos', exact: true })).toBeDisabled()
  await page.getByLabel('Archivos PDF', { exact: true }).setInputFiles({ name: 'grande.pdf', mimeType: 'application/pdf', buffer: Buffer.alloc(10 * 1024 * 1024 + 1) })
  await expect(page.getByRole('alert')).toContainText('hasta 10 MB')
})

test('Borrar carpeta confirma alcance, restaura foco al cancelar y conserva clave tras409', async ({ page }, testInfo) => {
  await setup(page)
  let blocked = true; let deleted = false
  const keys: string[] = []
  await page.route('**/api/v1/regulatory/cases?**', route => route.fulfill({ json: deleted ? [] : [entry] }))
  await page.route('**/api/v1/regulatory/folders', async route => {
    keys.push(route.request().headers()['idempotency-key'])
    expect(route.request().method()).toBe('DELETE')
    expect(route.request().postDataJSON()).toEqual({ kind: 'folder', path: ['SRI', 'IVA'] })
    if (blocked) return route.fulfill({ status: 409, json: { detail: 'La carpeta contiene documentos o presentaciones.' } })
    deleted = true
    await route.fulfill({ json: { deletedCaseIds: [entry.id], deletedFolderNames: 1 } })
  })
  await expect(page.getByRole('button', { name: 'Borrar carpeta SRI', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: 'SRI', exact: true }).click()
  const opener = page.getByRole('button', { name: 'Borrar carpeta IVA', exact: true })
  await opener.click()
  let dialog = page.getByRole('dialog', { name: 'Borrar carpeta', exact: true })
  await expect(dialog.getByRole('button', { name: 'Cancelar', exact: true })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(opener).toBeFocused()
  await opener.click()
  dialog = page.getByRole('dialog', { name: 'Borrar carpeta', exact: true })
  await expect(dialog).toContainText('Se eliminará 1 expediente vacío')
  await expect(dialog.getByRole('button', { name: 'Borrar', exact: true })).toBeDisabled()
  await dialog.getByRole('checkbox').check()
  await dialog.getByRole('button', { name: 'Borrar', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('contiene documentos')
  await expect(opener).toBeVisible()
  await page.screenshot({ path: `/private/tmp/iaerp-regulatory-delete-${testInfo.project.name}.png`, fullPage: true })
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  blocked = false
  await dialog.getByRole('button', { name: 'Borrar', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await expect(opener).toHaveCount(0)
  expect(keys).toHaveLength(2)
  expect(keys[0]).toBe(keys[1])
})

test('El lector no ve acciones para borrar carpetas ni expedientes', async ({ page }) => {
  await setup(page, false)
  await page.getByRole('button', { name: 'SRI', exact: true }).click()
  await expect(page.getByRole('button', { name: /^Borrar/ })).toHaveCount(0)
  for (const name of ['IVA', '2026']) await page.getByRole('button', { name, exact: true }).click()
  await page.getByRole('button', { name: entry.periodLabel, exact: true }).click()
  await expect(page.getByRole('button', { name: /^Borrar/ })).toHaveCount(0)
})
