import * as Sentry from '@sentry/browser'

import { getLastCorrelationId, postClientError } from './api'

export type FrontendErrorSource = 'window.onerror' | 'unhandledrejection' | 'error-boundary'
type ErrorKind = 'Error' | 'TypeError' | 'RangeError' | 'ReferenceError' | 'SyntaxError' | 'UnknownError'
export type FrontendErrorReport = {
  eventId: string
  source: FrontendErrorSource
  kind: ErrorKind
  message: string
  correlationId: string | null
}

const errorDsn = import.meta.env.VITE_ERROR_DSN
let sentryInitialized = false
let windowStartedAt = 0
let reportsInWindow = 0
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

function errorKind(error: unknown): ErrorKind {
  // Do not read a custom name/message/stack: they can contain private data.
  if (error instanceof TypeError) return 'TypeError'
  if (error instanceof RangeError) return 'RangeError'
  if (error instanceof ReferenceError) return 'ReferenceError'
  if (error instanceof SyntaxError) return 'SyntaxError'
  return error instanceof Error ? 'Error' : 'UnknownError'
}

/** Only catalogued metadata leaves this function, even for console/Sentry. */
export function reportFrontendError(error: unknown, source: FrontendErrorSource, _componentStack?: string): void {
  const now = Date.now()
  if (now - windowStartedAt >= 60_000) {
    windowStartedAt = now
    reportsInWindow = 0
  }
  if (reportsInWindow >= 10) return
  reportsInWindow += 1
  const lastCorrelation = getLastCorrelationId()
  const report: FrontendErrorReport = {
    eventId: crypto.randomUUID(),
    source,
    kind: errorKind(error),
    message: 'La interfaz encontró un error.',
    correlationId: lastCorrelation && uuid.test(lastCorrelation) ? lastCorrelation : null,
  }
  console.error('[frontend-error]', JSON.stringify(report))
  const { message: _message, ...payload } = report
  void postClientError(payload)

  if (!errorDsn) return
  try {
    if (!sentryInitialized) {
      Sentry.init({
        dsn: errorDsn,
        environment: import.meta.env.MODE,
        release: 'iaerp-frontend@0.0.0',
        defaultIntegrations: false,
        sendDefaultPii: false,
        beforeSend: (event) => ({
          type: undefined,
          event_id: event.event_id,
          level: 'error',
          message: 'La interfaz encontró un error.',
          tags: event.tags,
        }),
      })
      sentryInitialized = true
    }
    Sentry.captureEvent({ level: 'error', message: report.message, tags: { source: report.source, kind: report.kind, correlation_id: report.correlationId ?? '' } })
  } catch {
    // Optional tracking cannot disrupt the screen or recursively report itself.
  }
}
