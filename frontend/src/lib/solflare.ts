// Solflare Notifications client (backend: app/api/solflare.py). Alerts reach the wallet only for act-tier events.
import { getSessionId } from './api'

export interface SolflareStatus {
  public_key: string
  /** the server can send (SOLFLARE_NOTIFY_KEY set) */
  configured: boolean
  domain: string
  /** subscribed to Sidereon inside Solflare; null = Solflare did not answer */
  subscribed: boolean | null
  /** Solflare's "transactional" topic is on (our alerts use it) */
  transactional: boolean | null
  app_listed: boolean | null
  /** this session sends its alerts to this wallet */
  opted_in: boolean
  sent_24h: number
  /** sign this to opt in */
  message: string
}

export interface SolflareTestResult {
  sent: boolean
  reason: string
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/api${path}`, {
      method,
      headers: { Accept: 'application/json', 'X-Sidereon-Session': getSessionId(), ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new Error('Sidereon is offline right now.')
  }
  const out = await res.json().catch(() => null)
  if (!res.ok) throw new Error(typeof out?.detail === 'string' ? out.detail : 'Something went wrong.')
  return out as T
}

const pk = (k: string) => `public_key=${encodeURIComponent(k)}`

export const solflareApi = {
  status: (publicKey: string) => call<SolflareStatus>('GET', `/solflare/status?${pk(publicKey)}`),
  optIn: (publicKey: string, message: string, signature: string) =>
    call<SolflareStatus>('POST', '/solflare/alerts', { public_key: publicKey, message, signature }),
  optOut: (publicKey: string) => call<SolflareStatus>('DELETE', `/solflare/alerts?${pk(publicKey)}`),
  test: (publicKey: string) => call<SolflareTestResult>('POST', `/solflare/test?${pk(publicKey)}`),
}
