import Keycloak from 'keycloak-js'
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type PropsWithChildren,
} from 'react'

import { configureApiTokenProvider } from './api'

type AuthState = {
  mode: 'dev' | 'oidc'
  loading: boolean
  authenticated: boolean
  authError: string
  displayName: string
  getToken: () => Promise<string>
  loginDev: (email: string, tenantId: string) => Promise<void>
  loginOidc: (organizationAlias: string) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthState | null>(null)
const authMode: 'dev' | 'oidc' =
  import.meta.env.VITE_AUTH_MODE === 'oidc' ? 'oidc' : 'dev'
const apiUrl = import.meta.env.VITE_API_URL ?? '/api/v1'
const storageKey = 'iaerp.auth.v1'
const oidcInitializationTimeoutMs = 10_000
// Alias de organización elegido en el login OIDC. El backend exige que el token
// traiga EXACTAMENTE una organización (scope `organization:<alias>`). Un usuario
// puede pertenecer a varias, así que hay que recordar cuál eligió y re-pedir ese
// scope en cada carga; si no, `check-sso` genera un token sin (o con varias)
// organización y el backend responde "Token must contain exactly one organization".
const orgAliasKey = 'iaerp.auth.org'

const keycloak = new Keycloak({
  url: import.meta.env.VITE_KEYCLOAK_URL ?? 'http://localhost:8080',
  realm: import.meta.env.VITE_KEYCLOAK_REALM ?? 'iaerp',
  clientId: import.meta.env.VITE_KEYCLOAK_CLIENT_ID ?? 'iaerp-web',
})

type StoredAuth = {
  token: string
  displayName: string
}

function readStoredAuth(): StoredAuth | null {
  try {
    const value = sessionStorage.getItem(storageKey)
    return value ? (JSON.parse(value) as StoredAuth) : null
  } catch {
    sessionStorage.removeItem(storageKey)
    return null
  }
}

export function AuthProvider({ children }: PropsWithChildren) {
  const [stored, setStored] = useState<StoredAuth | null>(() =>
    authMode === 'dev' ? readStoredAuth() : null,
  )
  const [loading, setLoading] = useState(authMode !== 'dev')
  const [keycloakReady, setKeycloakReady] = useState(false)
  const [authError, setAuthError] = useState('')

  useEffect(() => {
    if (authMode === 'dev') return

    const savedAlias = localStorage.getItem(orgAliasKey)
    const initializationTimeout = window.setTimeout(() => {
      localStorage.removeItem(orgAliasKey)
      setKeycloakReady(false)
      setAuthError(
        'La autenticación tardó demasiado. Verifica el alias de empresa e intenta nuevamente.',
      )
      setLoading(false)
    }, oidcInitializationTimeoutMs)

    void keycloak
      .init({
        // Sin una empresa ya confirmada no hay un contexto tenant seguro que
        // recuperar. Ejecutar `check-sso` en ese caso puede reusar una sesión
        // de Keycloak cuyo intento de organización falló y provocar un ciclo
        // de redirecciones silenciosas. `init` sigue procesando normalmente
        // cualquier callback OIDC presente en la URL.
        onLoad: savedAlias ? 'check-sso' : undefined,
        pkceMethod: 'S256',
        checkLoginIframe: false,
        // Re-pide la organización elegida para que el token de `check-sso`
        // (recarga) traiga exactamente esa una; si no, el backend lo rechaza.
        scope: savedAlias ? `organization:${savedAlias}` : undefined,
      })
      .then((authenticated) => {
        const org = keycloak.tokenParsed?.organization as
          | Record<string, unknown>
          | undefined
        const aliases =
          org && typeof org === 'object' ? Object.keys(org) : []
        const hasExactlyOneOrg = aliases.length === 1

        if (authenticated && hasExactlyOneOrg) {
          localStorage.setItem(orgAliasKey, aliases[0] ?? '')
          setAuthError('')
          setKeycloakReady(true)
        } else {
          setKeycloakReady(false)
        }
        if (authenticated && !hasExactlyOneOrg) {
          localStorage.removeItem(orgAliasKey)
          setAuthError(
            'La empresa indicada no está asociada a tu usuario. Verifica el alias e intenta nuevamente.',
          )
        }
      })
      .catch(() => {
        localStorage.removeItem(orgAliasKey)
        setKeycloakReady(false)
        setAuthError(
          'No se pudo conectar con el servicio de autenticación. Intenta nuevamente.',
        )
      })
      .finally(() => {
        window.clearTimeout(initializationTimeout)
        setLoading(false)
      })

    return () => window.clearTimeout(initializationTimeout)
  }, [])

  async function loginDev(email: string, tenantId: string) {
    const response = await fetch(`${apiUrl}/dev/token`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, tenantId, scopes: [] }),
    })
    if (!response.ok) throw new Error('Usuario o empresa de desarrollo no válidos')
    const body = (await response.json()) as { accessToken: string }
    const displayName = email.split('@')[0] || 'Usuario'
    const next = { token: body.accessToken, displayName }
    sessionStorage.setItem(storageKey, JSON.stringify(next))
    setStored(next)
  }

  const getToken = useCallback(async (forceRefresh = false) => {
    if (authMode === 'dev') {
      if (!stored?.token) throw new Error('Sesión no disponible')
      return stored.token
    }
    await keycloak.updateToken(forceRefresh ? -1 : 30)
    if (!keycloak.token) throw new Error('Sesión no disponible')
    return keycloak.token
  }, [stored])

  useEffect(() => {
    configureApiTokenProvider(getToken)
    return () => configureApiTokenProvider(null)
  }, [getToken])

  async function loginOidc(organizationAlias: string) {
    const alias = organizationAlias.trim().toLowerCase()
    if (!/^[a-z0-9][a-z0-9-]{1,62}$/.test(alias)) {
      throw new Error('El alias de empresa no es válido')
    }
    // No se persiste un alias todavía no confirmado: si Keycloak lo rechaza,
    // guardarlo aquí haría que el siguiente `check-sso` repita el scope
    // inválido y deje la aplicación atrapada en la pantalla de carga. El alias
    // se guarda arriba únicamente después de recibir exactamente una
    // organización en el access token.
    localStorage.removeItem(orgAliasKey)
    setAuthError('')
    await keycloak.login({
      redirectUri: window.location.origin,
      scope: `openid organization:${alias}`,
    })
  }

  async function logout() {
    const state = { ...window.history.state }
    delete state.iaerpView
    delete state.purchaseView
    delete state.taxView
    window.history.replaceState(state, '')
    if (authMode === 'dev') {
      sessionStorage.removeItem(storageKey)
      setStored(null)
      return
    }
    localStorage.removeItem(orgAliasKey)
    setAuthError('')
    await keycloak.logout({ redirectUri: window.location.origin })
  }

  const displayName =
    stored?.displayName ??
    keycloak.tokenParsed?.name ??
    keycloak.tokenParsed?.preferred_username ??
    'Usuario'

  return (
    <AuthContext.Provider
      value={{
        mode: authMode,
        loading,
        authenticated: authMode === 'dev' ? Boolean(stored) : keycloakReady,
        authError,
        displayName,
        getToken,
        loginDev,
        loginOidc,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

// oxlint-disable-next-line react/only-export-components
export function useAuth(): AuthState {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used inside AuthProvider')
  return value
}
