// Telegram / WhatsApp alerts client (backend: app/api/notify.py). The autopilot's act items and check-ups go to the
// linked chat; the chat can also ask the analyst.
import { getSessionId } from './api'

export type ChatChannel = 'telegram' | 'whatsapp'

export interface ChannelStatus {
  channel: ChatChannel
  /** the server has this channel's credentials */
  configured: boolean
  linked: boolean
  /** the chat's display name */
  name: string | null
  /** @bot or +number we message from */
  handle: string | null
  sent_24h: number
}

export interface ChatStatus {
  telegram: ChannelStatus
  whatsapp: ChannelStatus
}

export interface LinkCode {
  channel: ChatChannel
  code: string
  /** opens the chat with the code filled in */
  url: string | null
  expires_at: string
}

export interface ChatTestResult {
  sent: boolean
  reason: string
}

async function call<T>(method: string, path: string): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/api${path}`, { method, headers: { Accept: 'application/json', 'X-Sidereon-Session': getSessionId() } })
  } catch {
    throw new Error('Sidereon is offline right now.')
  }
  const out = await res.json().catch(() => null)
  if (!res.ok) throw new Error(typeof out?.detail === 'string' ? out.detail : 'Something went wrong.')
  return out as T
}

export const notifyApi = {
  status: () => call<ChatStatus>('GET', '/notify/status'),
  link: (channel: ChatChannel) => call<LinkCode>('POST', `/notify/link?channel=${channel}`),
  unlink: (channel: ChatChannel) => call<ChatStatus>('DELETE', `/notify/link?channel=${channel}`),
  test: (channel: ChatChannel) => call<ChatTestResult>('POST', `/notify/test?channel=${channel}`),
}
