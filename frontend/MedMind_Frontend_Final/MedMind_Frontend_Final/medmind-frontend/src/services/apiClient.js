// MedMind API Client Adapter
// Handles communication with the FastAPI backend when VITE_USE_MOCK=false.
//
// One place owns:
//   - the bearer token (stored where it is read: localStorage under TOKEN_KEY)
//   - the multi-tenant routing header
//   - request timeouts (AbortController)
//   - 401/403 handling (clear the session and hand off to the app's logout/redirect handler)
//   - error surfacing: the API's { detail } body becomes the Error message
//   - the single snake_case <-> camelCase mapping layer every service relies on

// import.meta.env is undefined outside Vite (for example when the test suite imports this module).
const ENV = import.meta.env || {}

export const USE_MOCK = ENV.VITE_USE_MOCK !== 'false'
export const API_BASE = ENV.VITE_API_BASE_URL || 'http://localhost:8000'
export const REQUEST_TIMEOUT_MS = 15000

export const TOKEN_KEY = 'medmind_token'

const hasStorage = () => typeof localStorage !== 'undefined'

// The token lives in localStorage so every caller reads the same value that login wrote.
export const getToken = () => {
  try {
    return hasStorage() ? localStorage.getItem(TOKEN_KEY) : null
  } catch {
    return null
  }
}

export const setToken = token => {
  try {
    if (!hasStorage()) return
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    // Private-mode / quota failures must never break a login.
  }
}

let unauthorizedHandler = null
// Registered by the session owner (context/DemoContext.jsx): logs out and redirects to /login.
export const setUnauthorizedHandler = fn => {
  unauthorizedHandler = typeof fn === 'function' ? fn : null
}

export class ApiError extends Error {
  constructor(message, { status = 0, detail = null, body = null, code = 'http' } = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.body = body
    this.code = code
  }
}

// ---------------------------------------------------------------------------
// Key mapping: the API speaks snake_case, the UI speaks camelCase.
// Services call the api* helpers and get camelCase back; request bodies are
// converted back to snake_case on the way out.
// ---------------------------------------------------------------------------

export const toCamel = key => key.replace(/_([a-z0-9])/g, (_, c) => c.toUpperCase())
export const toSnake = key =>
  key
    .replace(/([a-z0-9])([A-Z])/g, '$1_$2')
    .replace(/^_/, '')
    .toLowerCase()

const mapKeys = (value, fn) => {
  if (Array.isArray(value)) return value.map(v => mapKeys(v, fn))
  if (value && typeof value === 'object' && !(value instanceof Date) && !(typeof FormData !== 'undefined' && value instanceof FormData)) {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [fn(k), mapKeys(v, fn)]))
  }
  return value
}

export const camelize = value => mapKeys(value, toCamel)
export const snakeize = value => mapKeys(value, toSnake)

// ---------------------------------------------------------------------------
// Headers
// ---------------------------------------------------------------------------

export const getHeaders = () => {
  const headers = {
    Accept: 'application/json',
    'Content-Type': 'application/json'
  }
  const token = getToken()
  if (token) headers['Authorization'] = `Bearer ${token}`
  const tenantId = ENV.VITE_TENANT_ID
  if (tenantId) {
    const tenantHeader = ENV.VITE_TENANT_HEADER || 'X-Tenant-ID'
    headers[tenantHeader] = tenantId
  }
  return headers
}

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

const detailToMessage = detail => {
  if (!detail) return null
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map(d => (d && typeof d === 'object' ? d.msg || d.message || JSON.stringify(d) : String(d)))
      .filter(Boolean)
      .join('; ')
  }
  if (typeof detail === 'object') return detail.message || JSON.stringify(detail)
  return String(detail)
}

async function buildError(response, method, path) {
  let body = null
  try {
    body = await response.json()
  } catch {
    // Non-JSON error body (proxy page, empty 502...): fall back to the status line.
  }
  const detail = body && typeof body === 'object' ? body.detail ?? body.message ?? body.error ?? null : null
  const message = detailToMessage(detail) || `${method} ${path} failed with status ${response.status}`
  const unauthorized = response.status === 401 || response.status === 403
  return new ApiError(message, {
    status: response.status,
    detail,
    body,
    code: unauthorized ? 'unauthorized' : 'http'
  })
}

// ---------------------------------------------------------------------------
// Request core
// ---------------------------------------------------------------------------

async function request(method, path, { body, params, timeoutMs = REQUEST_TIMEOUT_MS, signal } = {}) {
  const url = new URL(path, API_BASE)
  if (params) {
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') url.searchParams.set(toSnake(k), v)
    })
  }

  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null
  let timedOut = false
  const timer = controller
    ? setTimeout(() => {
        timedOut = true
        controller.abort()
      }, timeoutMs)
    : null

  if (controller && signal) {
    if (signal.aborted) controller.abort()
    else signal.addEventListener('abort', () => controller.abort(), { once: true })
  }

  try {
    const response = await fetch(url.toString(), {
      method,
      headers: getHeaders(),
      body: body === undefined ? undefined : JSON.stringify(snakeize(body)),
      signal: controller ? controller.signal : undefined
    })

    if (response.status === 401 || response.status === 403) {
      const error = await buildError(response, method, path)
      setToken(null)
      if (unauthorizedHandler) {
        try {
          unauthorizedHandler(error, response.status)
        } catch {
          // The handler owns its own failures; the caller still gets the ApiError.
        }
      }
      throw error
    }

    if (!response.ok) throw await buildError(response, method, path)

    if (response.status === 204) return null
    const text = await response.text()
    if (!text) return null
    try {
      return camelize(JSON.parse(text))
    } catch {
      return text
    }
  } catch (error) {
    if (error instanceof ApiError) throw error
    if (timedOut) {
      throw new ApiError(`${method} ${path} timed out after ${timeoutMs} ms`, { code: 'timeout' })
    }
    if (error && error.name === 'AbortError') {
      throw new ApiError(`${method} ${path} was cancelled`, { code: 'aborted' })
    }
    throw new ApiError(`${method} ${path} could not reach the server (${(error && error.message) || 'network error'})`, {
      code: 'network'
    })
  } finally {
    if (timer) clearTimeout(timer)
  }
}

// ---------------------------------------------------------------------------
// Verbs
// ---------------------------------------------------------------------------

export const apiGet = (path, params = {}, options = {}) => request('GET', path, { ...options, params })
export const apiPost = (path, body = {}, options = {}) => request('POST', path, { ...options, body })
export const apiPut = (path, body = {}, options = {}) => request('PUT', path, { ...options, body })
export const apiPatch = (path, body = {}, options = {}) => request('PATCH', path, { ...options, body })
export const apiDelete = (path, options = {}) => request('DELETE', path, options)

export const delay = (val, ms = 250) => new Promise(res => setTimeout(() => res(val), ms))
