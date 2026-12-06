import type { Attestation } from './types'

export type Cluster = 'devnet' | 'mainnet-beta'

export interface ReceiptCheck {
  label: string
  ok: boolean
}

export interface ReceiptEvent {
  id: string
  p: number
  swing_usd?: number
  severity?: string
  q?: string
}

export interface ReceiptSummary {
  as_of?: string
  wallet?: string | null
  total_value_usd?: number
  holdings?: [string, number][]
  horizon_days?: number
  var95_usd?: number
  cvar95_usd?: number
  prob_loss_10pct?: number
  top_events?: ReceiptEvent[]
}

export interface MemoFields {
  hash_prefix: string
  var95?: number
  cvar95?: number
  v?: number
  h?: number
  ev?: number
  events: { id: string; p: number }[]
}

export interface Verification {
  status: 'match' | 'mismatch' | 'unknown' | 'not_a_receipt' | 'not_found'
  signature: string
  cluster: Cluster
  explorer_url: string
  block_time: string | null
  slot: number | null
  signer: string | null
  memo: string | null
  memo_fields: MemoFields | null
  snapshot_hash: string | null
  summary: ReceiptSummary | null
  source: 'receipt' | 'sidereon' | 'none'
  checks: ReceiptCheck[]
}

export interface ReceiptItem {
  signature: string
  cluster: Cluster
  block_time: string | null
  memo: string
  memo_fields: MemoFields
  known: boolean
  failed: boolean
  explorer_url: string
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/api${path}`, { ...init, headers: { Accept: 'application/json', ...(init?.body ? { 'Content-Type': 'application/json' } : {}) } })
  } catch {
    throw new Error('Sidereon is offline right now.')
  }
  const body = await res.json().catch(() => null)
  if (!res.ok) throw new Error(typeof body?.detail === 'string' ? body.detail : 'Could not check the receipt.')
  return body as T
}

const q = (cluster: Cluster) => (cluster === 'devnet' ? '' : `?cluster=${cluster}`)

export const receiptsApi = {
  verify: (signature: string, cluster: Cluster = 'devnet') =>
    call<Verification>(`/attest/verify/${encodeURIComponent(signature)}${q(cluster)}`),
  verifyFile: (signature: string, cluster: Cluster, summary: unknown) =>
    call<Verification>('/attest/verify', { method: 'POST', body: JSON.stringify({ signature, cluster, summary }) }),
  history: (wallet: string, cluster: Cluster = 'devnet') =>
    call<ReceiptItem[]>(`/attest/history?wallet=${encodeURIComponent(wallet)}${cluster === 'devnet' ? '' : `&cluster=${cluster}`}`),
  attach: (hash: string, signature: string) =>
    call<{ ok: boolean }>(`/attest/${hash}/signature`, { method: 'POST', body: JSON.stringify({ signature }) }),
}

export function verifyPath(signature: string, cluster: Cluster = 'devnet') {
  return `/app/verify/${signature}${q(cluster)}`
}

export function verifyUrl(signature: string, cluster: Cluster = 'devnet') {
  return `${window.location.origin}${verifyPath(signature, cluster)}`
}

/** The receipt file: the exact snapshot whose SHA-256 is in the memo, so anyone can recompute it. */
export function downloadReceipt(att: Attestation, signature: string) {
  const file = { v: 1, snapshot_hash: att.snapshot_hash, memo: att.memo, cluster: att.cluster, signature, summary: att.summary }
  const url = URL.createObjectURL(new Blob([JSON.stringify(file, null, 2)], { type: 'application/json' }))
  const a = Object.assign(document.createElement('a'), { href: url, download: `sidereon-receipt-${att.snapshot_hash.slice(0, 10)}.json` })
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
