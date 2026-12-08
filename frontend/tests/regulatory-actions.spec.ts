import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import type { Filing } from '../src/components/regulatory/regulatory'
import { mockDashboardEndpoints } from './dashboard-mocks'
import { navigateToSection } from './navigation'

const entry = { id: '44444444-4444-4444-8444-444444444444', authority: 'SRI', obligation: 'IVA', year: 2026, periodLabel: '2026-01', jurisdiction: null, status: 'PENDING' }
async function setup(page: Page, writable = true) {
  await page.route('**/api/v1/**', route => route.fulfill({ json: [] }))
  await mockDashboardEndpoints(page)
  await page.route('**/api/v1/tax/dashboard**', route => route.fulfill({ status: 204 }))
  await page.route('**/api/v1/dev/token', route => route.fulfill({ json: { accessToken: 'synthetic-token' } }))
  await page.route('**/api/v1/context', route => route.fulfill({ json: { tenantId: '11111111-1111-4111-8111-111111111111', name: 'Empresa sintética', ruc: '1799999999001', roles: [writable ? 'accountant' : 'viewer'], scopes: ['context:read', 'tax:read', ...(writable ? ['tax:write'] : [])], automationWritesEnabled: false } }))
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

const caseApi = '**/api/v1/regulatory/cases/' + entry.id
const fixtureDoc = (id: string, filename: string, role: 'RECEIPT' | 'DECLARATION') => ({
  id, filename, role, evidenceId: id, identityStatus: 'MATCHED', sha256: id[0].repeat(64),
})
const taxFields = [
  { key: 'company', label: 'Empresa', value: 'Compañía de ensayo', page: 1 },
  { key: 'ruc', label: 'RUC', value: '1799999999001', page: 1 },
  { key: 'period', label: 'Período', value: entry.periodLabel, page: 1 },
  { key: 'reference', label: 'Referencia', value: 'QA-2026-104', page: 1 },
  { key: 'filedOn', label: 'Fecha de presentación', value: '2026-02-10', page: 1 },
]
const credit = { code: '615', label: 'Crédito de prueba', amount: '0.00', page: 3 }

function reading(documentId: string, fields = taxFields) {
  return { documentId, status: 'READABLE', identityStatus: 'MATCHED', periodMismatch: false, fields, amounts: [credit], warnings: [], pageCount: 4, readerVersion: 1 }
}

test('Carga múltiple muestra resultados por archivo y reintenta sólo fallidos con su misma clave', async ({ page }, testInfo) => {
  await setup(page)
  await page.route(caseApi + '/documents/*/reading', route => {
    const id = new URL(route.request().url()).pathname.split('/').at(-2)!
    return route.fulfill({ json: reading(id, [{ key: 'reference', label: 'Referencia', value: 'QA-' + id, page: 1 }]) })
  })
  const requests: Array<{ key: string; filename: string }> = []
  let failing = true
  await page.route('**/api/v1/regulatory/cases/' + entry.id + '/documents', async route => {
    const body = route.request().postDataBuffer()!.toString()
    const filename = body.includes('declaracion.pdf') ? 'declaracion.pdf' : 'acuse.pdf'
    requests.push({ key: route.request().headers()['idempotency-key'], filename })
    if (filename === 'acuse.pdf' && failing) return route.fulfill({ status: 503, json: { detail: 'Archivo temporalmente no disponible' } })
    await route.fulfill({ status: 201, json: { id: filename, evidenceId: filename, filename, role: filename === 'acuse.pdf' ? 'RECEIPT' : 'DECLARATION', identityStatus: 'MATCHED', sha256: 'a'.repeat(64) } })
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
  await page.screenshot({ path: testInfo.outputPath('iaerp-regulatory-upload.png'), fullPage: true })
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([])
  failing = false
  await page.getByRole('button', { name: 'Reintentar pendientes', exact: true }).click()
  await expect(page.getByText('2 de 2 archivos guardados', { exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Ficha del PDF', exact: true })).toBeVisible()
  const selectedDocument = page.getByLabel('Documento de la ficha', { exact: true })
  await selectedDocument.selectOption({ label: 'acuse.pdf' })
  await expect(page.getByText('QA-acuse.pdf', { exact: false })).toBeVisible()
  await selectedDocument.selectOption({ label: 'declaracion.pdf' })
  await expect(page.getByText('QA-declaracion.pdf', { exact: false })).toBeVisible()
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
  await page.screenshot({ path: testInfo.outputPath('iaerp-regulatory-delete.png'), fullPage: true })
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

test('adjuntar un PDF abre la ficha sin registrar valores ni cambiar el mes vigente', async ({ page }) => {
  await setup(page)
  const declaration = fixtureDoc('12121212-1212-4212-8212-121212121212', 'declaracion.pdf', 'DECLARATION')
  let saved = false
  let filingWrites = 0
  await page.route(caseApi, route => route.fulfill({ json: { ...entry, documents: saved ? [declaration] : [], filings: [] } }))
  await page.route(caseApi + '/documents', route => {
    saved = true
    return route.fulfill({ status: 201, json: declaration })
  })
  await page.route(caseApi + '/documents/' + declaration.id + '/reading', route => route.fulfill({ json: reading(declaration.id) }))
  await page.route(caseApi + '/filings', route => { filingWrites++; return route.fulfill({ status: 409 }) })
  await openEntry(page)
  await page.getByRole('button', { name: 'Adjuntar documento' }).click()
  await page.getByLabel('Archivos PDF', { exact: true }).setInputFiles(pdf(declaration.filename))
  await page.getByRole('button', { name: 'Guardar archivos' }).click()
  await expect(page.getByRole('heading', { name: 'Ficha del PDF' })).toBeVisible()
  await expect(page.getByText('Compañía de ensayo', { exact: false })).toBeVisible()
  await page.getByRole('button', { name: 'Volver a documentos' }).click()
  await expect(page.getByRole('heading', { name: 'Presentación pendiente' })).toBeVisible()
  expect(filingWrites).toBe(0)
})

test('el contador lee el PDF guardado y sólo cambia la versión vigente al confirmar la sustitutiva', async ({ page }) => {
  await setup(page)
  const oldDeclaration = fixtureDoc('11111111-1111-4111-8111-111111111111', 'original.pdf', 'DECLARATION')
  const oldReceipt = fixtureDoc('22222222-2222-4222-8222-222222222222', 'acuse anterior.pdf', 'RECEIPT')
  const replacement = fixtureDoc('33333333-3333-4333-8333-333333333333', 'sustitutiva.pdf', 'DECLARATION')
  const receipt = fixtureDoc('55555555-5555-4555-8555-555555555555', 'acuse nuevo.pdf', 'RECEIPT')
  const filings: Filing[] = [{
    id: '77777777-7777-4777-8777-777777777777', version: 1, supersedesId: null,
    reason: null, confirmedBy: 'Contador de prueba', filedOn: '2026-02-01', reference: 'QA-ORIGINAL',
    declarationDocumentId: oldDeclaration.id, receiptDocumentId: oldReceipt.id,
    amounts: [{ ...credit, amount: '28.45' }],
  }]
  const documents = [oldDeclaration, oldReceipt, replacement, receipt]
  await page.route(caseApi, route => route.fulfill({ json: { ...entry, status: 'FILED', documents, filings } }))
  await page.route(caseApi + '/documents/' + replacement.id + '/reading', route => route.fulfill({ json: reading(replacement.id) }))
  let uploads = 0
  await page.route(caseApi + '/documents', route => { uploads++; return route.fulfill({ status: 409 }) })
  await page.route(caseApi + '/filings', route => {
    const payload = route.request().postDataJSON()
    expect(payload).toMatchObject({
      declarationDocumentId: replacement.id, receiptDocumentId: receipt.id, supersedesId: filings[0].id, fiscalMonth: 1,
      filedOn: '2026-02-10', reference: 'QA-2026-104', subjectRuc: '1799999999001',
      amounts: [{ ...credit, amount: '17.80', page: 4 }],
    })
    const next = { ...payload, id: '88888888-8888-4888-8888-888888888888', version: 2, confirmedBy: 'Contador de prueba' }
    filings.push(next)
    return route.fulfill({ status: 201, json: next })
  })
  await openEntry(page)
  await expect(page.getByRole('heading', { name: /Versión 1.*Vigente/ })).toBeVisible()
  await page.getByRole('button', { name: 'Leer documento ' + replacement.filename, exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Ficha del PDF' })).toBeVisible()
  await page.getByRole('button', { name: 'Revisar y confirmar', exact: true }).click()
  await expect(page.getByLabel('Declaración presentada')).toHaveValue(replacement.id)
  await expect(page.getByLabel('Importe USD')).toHaveValue('0.00')
  await expect(page.getByLabel('Página de la declaración')).toHaveValue('3')
  await page.getByLabel('Importe USD').fill('17.80')
  await page.getByLabel('Página de la declaración').fill('4')
  await page.getByLabel('Acuse de presentación').selectOption(receipt.id)
  await page.getByLabel('Motivo de la sustitución').fill('Corrección comprobada con el respaldo')
  expect(filings).toHaveLength(1)
  await page.getByRole('button', { name: 'Confirmar sustitutiva' }).click()
  await expect(page.getByRole('heading', { name: /Versión 2.*Vigente/ })).toBeVisible()
  await expect(page.getByRole('heading', { name: /Versión 1.*Sustituida/ })).toBeVisible()
  const published = page.getByLabel('Valores declarados en versión 2', { exact: true }).getByRole('row').filter({ hasText: '17.80' })
  await expect(published).toContainText('Crédito de prueba')
  const sourcePath = caseApi + '/documents/' + replacement.id + '/download?page=4'
  await page.route(sourcePath, route => route.fulfill({ json: { url: '/test-pdf-source#page=4' } }))
  await page.context().route('**/test-pdf-source', route => route.fulfill({ contentType: 'text/plain', body: 'Respaldo sintético' }))
  const viewerOpened = page.waitForEvent('popup')
  await published.getByRole('button', { name: 'Abrir página 4 del PDF' }).click()
  const viewer = await viewerOpened
  await expect(viewer).toHaveURL(/test-pdf-source#page=4$/)
  await viewer.close()
  expect(uploads).toBe(0)
})

test('la lectura de otro mes mantiene el aviso y no permite confirmar en el período abierto', async ({ page }) => {
  await setup(page)
  const document = fixtureDoc('98989898-9898-4898-8898-989898989898', 'otro-mes.pdf', 'DECLARATION')
  const receipt = fixtureDoc('78787878-7878-4878-8878-787878787878', 'acuse.pdf', 'RECEIPT')
  await page.route(caseApi, route => route.fulfill({ json: { ...entry, documents: [document, receipt], filings: [] } }))
  const otherMonth = '2026-02'
  await page.route(caseApi + '/documents/' + document.id + '/reading', route => route.fulfill({ json: {
    ...reading(document.id, [{ key: 'period', label: 'Período', value: otherMonth, page: 1 }]),
    periodMismatch: true, warnings: ['El período leído corresponde a otro mes.'],
  } }))
  await openEntry(page)
  await page.getByRole('button', { name: 'Leer documento ' + document.filename }).click()
  await expect(page.getByText('El período leído corresponde a otro mes.', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Revisar y confirmar' })).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Presentación pendiente' })).toBeVisible()
})


test('el contador revisa fechas ambiguas sin poder confirmar esa declaración', async ({ page }) => {
  await setup(page)
  const document = fixtureDoc('98989898-9898-4898-8898-989898989898', 'fechas.pdf', 'DECLARATION')
  const receipt = fixtureDoc('78787878-7878-4878-8878-787878787878', 'acuse.pdf', 'RECEIPT')
  await page.route(caseApi, route => route.fulfill({ json: { ...entry, documents: [document, receipt], filings: [] } }))
  await page.route(caseApi + '/documents/' + document.id + '/reading', route => route.fulfill({ json: {
    ...reading(document.id), conflictingFields: ['filedOn'], status: 'PARTIAL',
  } }))
  await openEntry(page)
  await page.getByRole('button', { name: 'Leer documento ' + document.filename }).click()
  await expect(page.getByText(/períodos fiscales contradictorios/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Revisar y confirmar' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Registrar presentación' })).toBeDisabled()
})
