// Solflare deeplinks (docs.solflare.com/solflare/technical/deeplinks).
// - browse: open this page inside Solflare's in-app browser, where the wallet is injected.
// - connect / signTransaction: from a phone browser with no wallet, hand the request to the Solflare app over an
//   x25519 + XSalsa20-Poly1305 channel (tweetnacl box) and come back here. Solflare answers by redirecting to this
//   origin with the encrypted result in the query; consumeSolflareReturn() reads it on that next page load.
// No web3.js here: this stays light enough for the app shell.
import bs58 from 'bs58'
import nacl from 'tweetnacl'

const UL = 'https://solflare.com/ul/v1'
const STORE = 'sidereon.solflare.link'
const PENDING = 'sidereon.solflare.pending'
const PENDING_MAX_MS = 15 * 60_000

export type SolflareCluster = 'mainnet-beta' | 'devnet'

/** What a signature was for, so the page Solflare returns to can finish the job. */
export type SolflareContext =
  | { kind: 'receipt'; hash: string; var95_usd: number | null; value_usd: number | null; cluster: SolflareCluster }
  | { kind: 'tx'; label: string }

export type SolflareReturn =
  | { kind: 'connect'; publicKey: string; back: string }
  | { kind: 'signed'; signature: string; cluster: SolflareCluster; ctx: SolflareContext | null; back: string }
  | { kind: 'error'; method: string; message: string; back: string }

interface Link {
  dapp: string // our x25519 secret key, base58
  solflare?: string // Solflare's x25519 public key, base58
  session?: string
  publicKey?: string
}

interface Pending {
  method: 'connect' | 'signTransaction'
  back: string
  at: number
  rpc?: string
  ctx?: SolflareContext | null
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

/** A phone browser with no wallet inside: the Solflare app is reached through deeplinks. */
export function needsDeeplink(): boolean {
  return isMobile() && !hasInjectedWallet()
}

/** Opens `url` (default: this page) in Solflare's in-app browser. */
export function browseUrl(url?: string, ref?: string): string {
  const here = typeof location === 'undefined' ? '' : location.href
  const origin = typeof location === 'undefined' ? '' : location.origin
  return `${UL}/browse/${encodeURIComponent(url ?? here)}?ref=${encodeURIComponent(ref ?? origin)}`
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

/** The wallet connected through the Solflare app, if any. */
export function deeplinkAccount(): string | null {
  const l = read<Link>(STORE)
  return l?.session && l.publicKey ? l.publicKey : null
}

export function forgetDeeplink() {
  write(STORE, null)
  write(PENDING, null)
}

let nextCtx: SolflareContext | null = null
/** Describe the next signature (consumed by the next signTransaction). */
export function setSolflareContext(ctx: SolflareContext | null) {
  nextCtx = ctx
}

// ------------------------------------------------------------------------------------------------ requests

function backPath() {
  return location.pathname + location.search + location.hash
}

/** Solflare appends its answer as a query string, so the redirect target is the bare path; `back` restores the rest. */
function redirectLink() {
  return location.origin + location.pathname
}

function go(url: string) {
  location.assign(url)
}

export function connectViaSolflare(cluster: SolflareCluster = 'mainnet-beta') {
  const kp = nacl.box.keyPair()
  write(STORE, { dapp: bs58.encode(kp.secretKey) } satisfies Link)
  write(PENDING, { method: 'connect', back: backPath(), at: Date.now() } satisfies Pending)
  const q = new URLSearchParams({
    app_url: location.origin,
    dapp_encryption_public_key: bs58.encode(kp.publicKey),
    redirect_link: redirectLink(),
    cluster,
  })
  go(`${UL}/connect?${q}`)
}

function shared(l: Link): Uint8Array | null {
  if (!l.solflare) return null
  try {
    return nacl.box.before(bs58.decode(l.solflare), bs58.decode(l.dapp))
  } catch {
    return null
  }
}

/** Ask the Solflare app to sign `tx` (serialized, unsigned); we submit it to `rpc` when Solflare sends it back. */
export function signViaSolflare(tx: Uint8Array, rpc: string) {
  const l = read<Link>(STORE)
  const key = l && shared(l)
  if (!l?.session || !key) throw new Error('Connect Solflare first.')
  const nonce = nacl.randomBytes(24)
  const payload = new TextEncoder().encode(JSON.stringify({ transaction: bs58.encode(tx), session: l.session }))
  write(PENDING, { method: 'signTransaction', back: backPath(), at: Date.now(), rpc, ctx: nextCtx } satisfies Pending)
  nextCtx = null
  const dappPublic = nacl.box.keyPair.fromSecretKey(bs58.decode(l.dapp)).publicKey
  const q = new URLSearchParams({
    dapp_encryption_public_key: bs58.encode(dappPublic),
    nonce: bs58.encode(nonce),
    redirect_link: redirectLink(),
    payload: bs58.encode(nacl.box.after(payload, nonce, key)),
  })
  go(`${UL}/signTransaction?${q}`)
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

/** True when this page load is Solflare answering a request we made (cheap: no crypto). */
export function hasSolflareReturn(): boolean {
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

const ERRORS: Record<string, string> = {
  '4001': 'You cancelled in Solflare.',
  '4100': 'Solflare did not authorise this request. Connect again.',
  '-32002': 'Solflare already has a request open.',
  '-32003': 'Solflare could not read the transaction.',
}

let consumed: Promise<SolflareReturn | null> | null = null

/**
 * Reads Solflare's answer on the page it redirected to (once per load). The session is stored synchronously, so a
 * wallet adapter created right after sees the connection; a signed transaction is then submitted to the RPC the
 * request named.
 */
export function consumeSolflareReturn(): Promise<SolflareReturn | null> {
  if (consumed) return consumed
  const pending = read<Pending>(PENDING)
  const p = params()
  if (!pending || !p || Date.now() - pending.at > PENDING_MAX_MS) return (consumed = Promise.resolve(null))
  write(PENDING, null)
  const back = pending.back || '/app'
  const fail = (message: string): SolflareReturn => ({ kind: 'error', method: pending.method, message, back })
  if (p.has('errorCode')) {
    const code = p.get('errorCode') ?? ''
    return (consumed = Promise.resolve(fail(ERRORS[code] ?? p.get('errorMessage') ?? 'Solflare returned an error.')))
  }
  const link = read<Link>(STORE)
  if (!link) return (consumed = Promise.resolve(fail('The Solflare link was lost. Connect again.')))

  if (pending.method === 'connect') {
    const solflare = p.get('solflare_encryption_public_key')
    const next: Link = { ...link, solflare: solflare ?? undefined }
    const key = shared(next)
    const out = key && decrypt<{ public_key: string; session: string }>(p.get('data')!, p.get('nonce')!, key)
    if (!out?.public_key || !out.session) return (consumed = Promise.resolve(fail('Could not read Solflare’s answer. Connect again.')))
    write(STORE, { ...next, session: out.session, publicKey: out.public_key } satisfies Link)
    return (consumed = Promise.resolve({ kind: 'connect', publicKey: out.public_key, back }))
  }

  const key = shared(link)
  const out = key && decrypt<{ transaction: string }>(p.get('data')!, p.get('nonce')!, key)
  if (!out?.transaction || !pending.rpc) return (consumed = Promise.resolve(fail('Could not read the signed transaction.')))
  const cluster: SolflareCluster = /devnet/i.test(pending.rpc) ? 'devnet' : 'mainnet-beta'
  consumed = submit(pending.rpc, bs58.decode(out.transaction))
    .then((signature): SolflareReturn => ({ kind: 'signed', signature, cluster, ctx: pending.ctx ?? null, back }))
    .catch((e: unknown) => fail(e instanceof Error ? e.message : 'Could not send the transaction.'))
  return consumed
}
