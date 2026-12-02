export function linkedRegulatoryCase(): string {
  const id = new URLSearchParams(window.location.search).get('expediente') ?? ''
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id) ? id : ''
}

export function replaceRegulatoryLink(caseId: string) {
  const url = new URL(window.location.href)
  if (caseId) url.searchParams.set('expediente', caseId)
  else url.searchParams.delete('expediente')
  if (url.href !== window.location.href) window.history.replaceState(window.history.state, '', url)
}

export function regulatoryCaseHref(caseId: string): string {
  const query = new URLSearchParams({ expediente: caseId })
  return '?' + query.toString()
}
