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

const sampleDocument = {
  id: '55555555-5555-4555-8555-555555555555',
  evidenceId: '66666666-6666-4666-8666-666666666666',
  role: 'RECEIPT',
  filename: 'acuse-original.pdf',
  identityStatus: 'MATCHED',
  sha256: 'a'.repeat(64),
}
type Names = {
  folders: { path: string[]; name: string }[]
  cases: { id: string; name: string }[]
  documents: { id: string; name: string }[]
}

async function openCases(page: Page, writable: boolean, names: Names = { folders: [], cases: [], documents: [] }) {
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
  await page.route('**/api/v1/regulatory/cases?**', route => route.fulfill({ json: [sample] }))
  await page.route('**/api/v1/regulatory/cases/' + sample.id, route =>
    route.fulfill({ json: { ...sample, documents: [sampleDocument], filings: [] } }))
  await page.route('**/api/v1/regulatory/names', route => route.fulfill({ json: names }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Continuar' }).click()
  await navigateToSection(page, section)
  await expect(page.getByRole('heading', { name: section, exact: true })).toBeVisible()
}

test('el lector navega por organismo y cantón hasta el expediente sin controles de escritura', async ({ page }, testInfo) => {
  await openCases(page, false)
  await expect(page.getByRole('button', { name: 'Municipio', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /^Cambiar nombre/ })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Nuevo expediente' })).toHaveCount(0)
  await testInfo.attach('carpetas-raiz-' + testInfo.project.name, {
    body: await page.screenshot({ fullPage: true, animations: 'disabled' }), contentType: 'image/png',
  })
  await page.getByRole('button', { name: 'SRI', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Carpeta vacía' })).toBeVisible()
  await page.getByRole('navigation', { name: 'Ruta de carpetas' }).getByRole('button', { name: 'Empresa A' }).click()
  for (const folder of ['Municipio', 'Quito', sample.obligation, '2026']) {
    await page.getByRole('button', { name: folder, exact: true }).click()
  }
  await expect(page.getByText('REF-QA-001 · 2026')).toBeVisible()
  await page.getByRole('row').filter({ hasText: sample.periodLabel }).getByRole('button', { name: sample.periodLabel, exact: true }).click()
  await expect(page.getByRole('heading', { name: sample.periodLabel, exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Descargar ' + sampleDocument.filename })).toBeVisible()
  await expect(page.getByRole('button', { name: /^Cambiar nombre/ })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Adjuntar documento' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Registrar presentación' })).toHaveCount(0)
  await testInfo.attach('archivos-expediente-' + testInfo.project.name, {
    body: await page.screenshot({ fullPage: true, animations: 'disabled' }), contentType: 'image/png',
  })
  await page.getByRole('button', { name: 'Volver a expedientes' }).click()
  await expect(page.getByRole('row').filter({ hasText: sample.periodLabel })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Ruta de carpetas' })).toContainText('2026')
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
  await expect(page.getByRole('heading', { name: sample.periodLabel, exact: true })).toBeVisible()
})

async function rename(page: Page, currentName: string, nextName: string) {
  await page.getByRole('button', { name: 'Cambiar nombre de ' + currentName, exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Cambiar nombre' })
  await dialog.getByRole('textbox', { name: 'Nuevo nombre' }).fill(nextName)
  await dialog.getByRole('button', { name: 'Guardar' }).click()
  return dialog
}

test('los nombres de carpeta, expediente y PDF sobreviven a la recarga y conservan sus identificadores', async ({ page }) => {
  const names: Names = { folders: [], cases: [], documents: [] }
  await openCases(page, true, names)
  const writes: object[] = []
  await page.route('**/api/v1/regulatory/names', async route => {
    if (route.request().method() !== 'PUT') return route.fallback()
    const body = route.request().postDataJSON()
    writes.push(body)
    expect(route.request().headers()['idempotency-key']).toBeTruthy()
    if (body.kind === 'folder') names.folders.push({ path: body.path, name: body.name })
    if (body.kind === 'case') names.cases.push({ id: body.id, name: body.name })
    if (body.kind === 'document') names.documents.push({ id: body.id, name: body.name })
    return route.fulfill({ json: { name: body.name } })
  })

  await expect(await rename(page, 'Municipio', 'Archivo municipal')).toBeHidden()
  await page.reload()
  await navigateToSection(page, section)
  for (const folder of ['Archivo municipal', 'Quito', sample.obligation, '2026']) {
    await page.getByRole('button', { name: folder, exact: true }).click()
  }
  await expect(await rename(page, sample.periodLabel, 'Patente anual')).toBeHidden()
  await page.getByRole('button', { name: 'Patente anual', exact: true }).click()
  await expect(page).toHaveURL(new RegExp('expediente=' + sample.id))
  await expect(await rename(page, sampleDocument.filename, 'Acuse municipal.pdf')).toBeHidden()

  await page.reload()
  await expect(page.getByRole('heading', { name: 'Patente anual', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Descargar Acuse municipal.pdf', exact: true })).toBeVisible()
  expect(writes).toEqual([
    { kind: 'folder', path: ['MUNICIPIO'], name: 'Archivo municipal' },
    { kind: 'case', id: sample.id, name: 'Patente anual' },
    { kind: 'document', id: sampleDocument.id, name: 'Acuse municipal.pdf' },
  ])
})

test('un fallo al renombrar mantiene el nombre guardado y permite cancelar el cambio', async ({ page }) => {
  await openCases(page, true)
  await page.route('**/api/v1/regulatory/names', route => route.request().method() === 'PUT'
    ? route.fulfill({ status: 403, json: { detail: 'Se requiere permiso de escritura.' } })
    : route.fallback())
  const dialog = await rename(page, 'Municipio', 'Trámites')
  await expect(dialog.getByRole('alert')).toContainText('Se requiere permiso de escritura.')
  await expect(dialog.getByRole('textbox', { name: 'Nuevo nombre' })).toHaveValue('Trámites')
  await dialog.getByRole('button', { name: 'Cancelar' }).click()
  await expect(page.getByRole('button', { name: 'Municipio', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Trámites', exact: true })).toHaveCount(0)
})
