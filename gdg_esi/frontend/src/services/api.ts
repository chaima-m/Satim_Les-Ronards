const configuredBase = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8088/api'
const normalizedBase = configuredBase.replace(/^http:\/\/localhost:8001(?=\/|$)/, 'http://localhost:8088')
const localApi = /^https?:\/\/(?:localhost|127\.0\.0\.1)(?=:\d+|\/|$)/.test(normalizedBase)
// When the web UI is opened from another device, `localhost` means that device.
// Point the API at the same LAN host as Vite instead of the user's own device.
const base = import.meta.env.DEV && localApi
  ? '/api'
  : (typeof window !== 'undefined' && window.location.hostname !== 'localhost' && window.location.hostname !== '127.0.0.1'
  ? normalizedBase.replace('localhost', window.location.hostname)
  : normalizedBase).replace(/\/$/, '')
export class ApiError extends Error { constructor(public status: number, message: string) { super(message) } }
async function fetchWithNetworkRetry(url: string, init: RequestInit): Promise<Response> {
  const method = (init.method || 'GET').toUpperCase()
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await fetch(url, init)
    } catch (error) {
      if (attempt > 0 || !['GET', 'HEAD'].includes(method) || init.signal?.aborted || !(error instanceof TypeError)) throw error
      await new Promise(resolve => setTimeout(resolve, 250))
    }
  }
}
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = localStorage.getItem('tf_token')
  let requestPath = path
  const scopedPath = /^\/(dashboard|forecasts|events|alerts|anomalies|infrastructure)(\/|\?|$)/.test(path)
  if (scopedPath && (init.method || 'GET').toUpperCase() === 'GET' && !/[?&]bank_id=/.test(path)) {
    const selectedBankId = localStorage.getItem('tf_bank_id')
    // Forecast/evaluation endpoints require one bank even when a central admin
    // is viewing the network-wide dashboard. Use the first listed bank as scope.
    const requiresBank = /^\/(forecasts|anomalies|infrastructure)(\/|\?|$)/.test(path)
    const bankId = selectedBankId || (requiresBank ? localStorage.getItem('tf_default_bank_id') : null)
    if (bankId) requestPath += `${path.includes('?') ? '&' : '?'}bank_id=${encodeURIComponent(bankId)}`
  }
  const response = await fetchWithNetworkRetry(`${base}${requestPath}`, { ...init, headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init.headers } })
  if (!response.ok) { let message = `Request failed (${response.status})`; try { const data = await response.json(); message = data.detail || message } catch {} throw new ApiError(response.status, message) }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}
