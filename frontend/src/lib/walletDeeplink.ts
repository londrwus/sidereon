// Phantom and Solflare deeplinks (docs.phantom.com/phantom-deeplinks, docs.solflare.com/solflare/technical/deeplinks).
// Both wallets speak the same protocol, only the host and the name of their key parameter differ.
// - browse: open a page inside the wallet's in-app browser, where the wallet is injected.
// - connect / signTransaction / signMessage / disconnect: from a phone browser with no wallet, hand the request to the wallet app
//   over an x25519 + XSalsa20-Poly1305 channel (tweetnacl box) and come back here. The wallet answers by redirecting
//   to this origin with the encrypted result in the query; consumeDeeplinkReturn() reads it on that next page load.
// No web3.js here: this stays light enough for the app shell.
import bs58 from 'bs58'
import nacl from 'tweetnacl'
import type { Instrument } from './types'

export type DeeplinkWallet = 'phantom' | 'solflare'

interface WalletSpec {
  name: string
  ul: string
  browse: string
  /** query parameter carrying the wallet's x25519 public key in the connect answer */
  keyParam: string
}

export const DEEPLINK_WALLETS: Record<DeeplinkWallet, WalletSpec> = {
  phantom: { name: 'Phantom', ul: 'https://phantom.com/ul/v1', browse: 'https://phantom.com/ul/browse', keyParam: 'phantom_encryption_public_key' },
  solflare: { name: 'Solflare', ul: 'https://solflare.com/ul/v1', browse: 'https://solflare.com/ul/v1/browse', keyParam: 'solflare_encryption_public_key' },
}

const STORE = (w: DeeplinkWallet) => `sidereon.deeplink.${w}`
const PENDING = 'sidereon.deeplink.pending'
const PENDING_MAX_MS = 15 * 60_000

export type DeeplinkCluster = 'mainnet-beta' | 'devnet'

/** What a signature was for, so the page the wallet returns to can finish the job. */
export type DeeplinkContext =
  | { kind: 'receipt'; hash: string; var95_usd: number | null; value_usd: number | null; cluster: DeeplinkCluster }
  | { kind: 'tx'; label: string }
  | {
      kind: 'hedge'
      market_id: string
      question: string
      side: 'yes' | 'no'
      instrument: Instrument
      shares: number
      cost_usd: number
      protected_loss_usd: number
    }
  | { kind: 'alerts' }

export type DeeplinkReturn = { wallet: DeeplinkWallet; back: string } & (
  | { kind: 'connect'; publicKey: string }
  | { kind: 'signed'; signature: string; cluster: DeeplinkCluster; ctx: DeeplinkContext | null }
  | { kind: 'message'; signature: string; message: string; publicKey: string; ctx: DeeplinkContext | null }
  | { kind: 'error'; method: string; message: string }
)

interface Link {
  dapp: string // our x25519 secret key, base58
  peer?: string // the wallet's x25519 public key, base58
  session?: string
  publicKey?: string
}

interface Pending {
  wallet: DeeplinkWallet
  method: 'connect' | 'signTransaction' | 'signMessage'
  back: string
  at: number
  rpc?: string
  message?: string
  ctx?: DeeplinkContext | null
}

// ------------------------------------------------------------------------------------------------ environment

export function isMobile(): boolean {
  if (typeof navigator === 'undefined') return false
  const ua = navigator.userAgent
  return /Android|iPhone|iPad|iPod|Mobile/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)
}

type Injected = { solflare?: { isSolflare?: boolean }; SolflareApp?: unknown; phantom?: { solana?: unknown }; solana?: unknown; backpack?: unknown }

export function hasInjectedWallet(): boolean {
  if (typeof window === 'undefined') return false
  const w = window as unknown as Injected
  return !!(w.solflare?.isSolflare || w.SolflareApp || w.phantom?.solana || w.solana || w.backpack)
}

/** A phone browser with no wallet inside: wallet apps are reached through deeplinks. */
export function needsDeeplink(): boolean {
  return isMobile() && !hasInjectedWallet()
}

/** Opens `url` (default: this page) in the wallet's in-app browser. */
export function browseUrl(wallet: DeeplinkWallet, url?: string, ref?: string): string {
  const here = typeof location === 'undefined' ? '' : location.href
  const origin = typeof location === 'undefined' ? '' : location.origin
  return `${DEEPLINK_WALLETS[wallet].browse}/${encodeURIComponent(url ?? here)}?ref=${encodeURIComponent(ref ?? origin)}`
}

// ------------------------------------------------------------------------------------------------ storage

function read<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(key)
    return raw ? (JSON.parse(raw) as T) : null
  } catch {
    return null
  }
}

function write(key: string, v: unknown) {
  try {
    if (v == null) localStorage.removeItem(key)
    else localStorage.setItem(key, JSON.stringify(v))
  } catch {
    /* private mode: the link just will not survive the round trip */
  }
}

/** The account connected through the wallet app, if any. */
export function deeplinkAccount(wallet: DeeplinkWallet): string | null {
  const l = read<Link>(STORE(wallet))
  return l?.session && l.publicKey ? l.publicKey : null
}

export function forgetDeeplink(wallet: DeeplinkWallet) {
  write(STORE(wallet), null)
  if (read<Pending>(PENDING)?.wallet === wallet) write(PENDING, null)
}

let nextCtx: DeeplinkContext | null = null
/** Describe the next signature (consumed by the next signTransaction). */
export function setDeeplinkContext(ctx: DeeplinkContext | null) {
  nextCtx = ctx
}

// ------------------------------------------------------------------------------------------------ requests

function backPath() {
  return location.pathname + location.search + location.hash
}

/** The wallet appends its answer as a query string, so the redirect target is the bare path; `back` restores the rest. */
function redirectLink() {
  return location.origin + location.pathname
}

function shared(l: Link): Uint8Array | null {
  if (!l.peer) return null
  try {
    return nacl.box.before(bs58.decode(l.peer), bs58.decode(l.dapp))
  } catch {
    return null
  }
}

/** An encrypted request on an existing session: `{...body, session}` boxed with the shared key. */
function sessionRequest(wallet: DeeplinkWallet, method: string, body: Record<string, unknown>): string {
  const l = read<Link>(STORE(wallet))
  const key = l && shared(l)
  if (!l?.session || !key) throw new Error(`Connect ${DEEPLINK_WALLETS[wallet].name} first.`)
  const nonce = nacl.randomBytes(24)
  const payload = new TextEncoder().encode(JSON.stringify({ ...body, session: l.session }))
  const q = new URLSearchParams({
    dapp_encryption_public_key: bs58.encode(nacl.box.keyPair.fromSecretKey(bs58.decode(l.dapp)).publicKey),
    nonce: bs58.encode(nonce),
    redirect_link: redirectLink(),
    payload: bs58.encode(nacl.box.after(payload, nonce, key)),
  })
  return `${DEEPLINK_WALLETS[wallet].ul}/${method}?${q}`
}

export function connectViaDeeplink(wallet: DeeplinkWallet, cluster: DeeplinkCluster = 'mainnet-beta') {
  const kp = nacl.box.keyPair()
  write(STORE(wallet), { dapp: bs58.encode(kp.secretKey) } satisfies Link)
  write(PENDING, { wallet, method: 'connect', back: backPath(), at: Date.now() } satisfies Pending)
  const q = new URLSearchParams({
    app_url: location.origin,
    dapp_encryption_public_key: bs58.encode(kp.publicKey),
    redirect_link: redirectLink(),
    cluster,
  })
  location.assign(`${DEEPLINK_WALLETS[wallet].ul}/connect?${q}`)
}

/** Ask the wallet app to sign `tx` (serialized, unsigned); we submit it to `rpc` when the wallet sends it back. */
export function signViaDeeplink(wallet: DeeplinkWallet, tx: Uint8Array, rpc: string) {
  const url = sessionRequest(wallet, 'signTransaction', { transaction: bs58.encode(tx) })
  write(PENDING, { wallet, method: 'signTransaction', back: backPath(), at: Date.now(), rpc, ctx: nextCtx } satisfies Pending)
  nextCtx = null
  location.assign(url)
}

/** Ask the wallet app to sign a UTF-8 message; the signature (base58) comes back on the next page load. */
export function signMessageViaDeeplink(wallet: DeeplinkWallet, message: Uint8Array) {
  const url = sessionRequest(wallet, 'signMessage', { message: bs58.encode(message), display: 'utf8' })
  const text = new TextDecoder().decode(message)
  write(PENDING, { wallet, method: 'signMessage', back: backPath(), at: Date.now(), message: text, ctx: nextCtx } satisfies Pending)
  nextCtx = null
  location.assign(url)
}

/**
 * Ends the session inside the wallet app too (its disconnect method), then forgets it here. Returns false when there
 * was no deeplink session to end. The wallet sends the user back to this page without an answer.
 */
export function disconnectViaDeeplink(wallet: DeeplinkWallet): boolean {
  let url: string
  try {
    url = sessionRequest(wallet, 'disconnect', {})
  } catch {
    return false
  }
  forgetDeeplink(wallet)
  location.assign(url)
  return true
}

// ------------------------------------------------------------------------------------------------ the way back

function decrypt<T>(data: string, nonce: string, key: Uint8Array): T | null {
  try {
    const out = nacl.box.open.after(bs58.decode(data), bs58.decode(nonce), key)
    return out ? (JSON.parse(new TextDecoder().decode(out)) as T) : null
  } catch {
    return null
  }
}

function params(): URLSearchParams | null {
  if (typeof location === 'undefined') return null
  const p = new URLSearchParams(location.search)
  return p.has('errorCode') || (p.has('data') && p.has('nonce')) ? p : null
}

/** True when this page load is a wallet app answering a request we made (cheap: no crypto). */
export function hasDeeplinkReturn(): boolean {
  const p = read<Pending>(PENDING)
  return !!p && Date.now() - p.at < PENDING_MAX_MS && !!params()
}

function toBase64(bytes: Uint8Array) {
  let s = ''
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(s)
}

async function submit(rpc: string, signed: Uint8Array): Promise<string> {
  const res = await fetch(rpc, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'sendTransaction', params: [toBase64(signed), { encoding: 'base64', maxRetries: 3 }] }),
  })
  const body = (await res.json().catch(() => null)) as { result?: string; error?: { message?: string } } | null
  if (!body?.result) throw new Error(body?.error?.message ?? 'The network did not accept the transaction.')
  return body.result
}

function errorText(code: string, name: string): string | null {
  switch (code) {
    case '4001':
      return `You cancelled in ${name}.`
    case '4100':
      return `${name} did not authorise this request. Connect again.`
    case '-32002':
      return `${name} already has a request open.`
    case '-32003':
      return `${name} could not read the transaction.`
    default:
      return null
  }
}

let consumed: Promise<DeeplinkReturn | null> | null = null

/**
 * Reads the wallet's answer on the page it redirected to (once per load). The session is stored synchronously, so a
 * wallet adapter created right after sees the connection; a signed transaction is then submitted to the RPC the
 * request named.
 */
export function consumeDeeplinkReturn(): Promise<DeeplinkReturn | null> {
  if (consumed) return consumed
  const pending = read<Pending>(PENDING)
  const p = params()
  if (!pending?.wallet || !p || Date.now() - pending.at > PENDING_MAX_MS) return (consumed = Promise.resolve(null))
  write(PENDING, null)
  const { wallet } = pending
  const spec = DEEPLINK_WALLETS[wallet]
  const back = pending.back || '/app'
  const fail = (message: string): DeeplinkReturn => ({ wallet, back, kind: 'error', method: pending.method, message })
  if (p.has('errorCode')) {
    const code = p.get('errorCode') ?? ''
    return (consumed = Promise.resolve(fail(errorText(code, spec.name) ?? p.get('errorMessage') ?? `${spec.name} returned an error.`)))
  }
  const link = read<Link>(STORE(wallet))
  if (!link) return (consumed = Promise.resolve(fail(`The ${spec.name} link was lost. Connect again.`)))

  if (pending.method === 'connect') {
    const next: Link = { ...link, peer: p.get(spec.keyParam) ?? undefined }
    const key = shared(next)
    const out = key && decrypt<{ public_key: string; session: string }>(p.get('data')!, p.get('nonce')!, key)
    if (!out?.public_key || !out.session) return (consumed = Promise.resolve(fail(`Could not read ${spec.name}’s answer. Connect again.`)))
    write(STORE(wallet), { ...next, session: out.session, publicKey: out.public_key } satisfies Link)
    return (consumed = Promise.resolve({ wallet, back, kind: 'connect', publicKey: out.public_key }))
  }

  const key = shared(link)
  if (pending.method === 'signMessage') {
    const out = key && decrypt<{ signature: string }>(p.get('data')!, p.get('nonce')!, key)
    if (!out?.signature || !link.publicKey || pending.message == null) return (consumed = Promise.resolve(fail('Could not read the signature.')))
    return (consumed = Promise.resolve({ wallet, back, kind: 'message', signature: out.signature, message: pending.message, publicKey: link.publicKey, ctx: pending.ctx ?? null }))
  }
  const out = key && decrypt<{ transaction: string }>(p.get('data')!, p.get('nonce')!, key)
  if (!out?.transaction || !pending.rpc) return (consumed = Promise.resolve(fail('Could not read the signed transaction.')))
  const cluster: DeeplinkCluster = /devnet/i.test(pending.rpc) ? 'devnet' : 'mainnet-beta'
  consumed = submit(pending.rpc, bs58.decode(out.transaction))
    .then((signature): DeeplinkReturn => ({ wallet, back, kind: 'signed', signature, cluster, ctx: pending.ctx ?? null }))
    .catch((e: unknown) => fail(e instanceof Error ? e.message : 'Could not send the transaction.'))
  return consumed
}
