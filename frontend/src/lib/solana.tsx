import { Buffer } from 'buffer'
import { useMemo, type ReactNode } from 'react'
import { ConnectionProvider, WalletProvider } from '@solana/wallet-adapter-react'
import { WalletModalProvider } from '@solana/wallet-adapter-react-ui'
import { WalletAdapterNetwork, type Adapter, type WalletError } from '@solana/wallet-adapter-base'
import { SolflareWalletAdapter } from '@solana/wallet-adapter-solflare'
import {
  Connection,
  PublicKey,
  Transaction,
  TransactionInstruction,
  VersionedTransaction,
  clusterApiUrl,
  LAMPORTS_PER_SOL,
} from '@solana/web3.js'
import { needsDeeplink } from './walletDeeplink'
import { PhantomDeeplinkAdapter, SolflareDeeplinkAdapter } from './deeplinkWalletAdapter'
import './wallet-modal.css'

const g = globalThis as unknown as { Buffer?: typeof Buffer }
if (!g.Buffer) g.Buffer = Buffer

// Browser calls go through the backend relay (/api/rpc): public RPC nodes answer 403 to browser origins and the
// Helius key stays server-side. No websocket behind it, so confirmations poll (pollingConfirm).
const relay = (cluster: string) =>
  typeof window === 'undefined' ? clusterApiUrl(cluster as WalletAdapterNetwork) : `${window.location.origin}/api/rpc?cluster=${cluster}`
export const DEVNET_RPC: string = import.meta.env.VITE_SOLANA_RPC_DEVNET || relay(WalletAdapterNetwork.Devnet)
export const MAINNET_RPC: string = import.meta.env.VITE_SOLANA_RPC_MAINNET || relay('mainnet-beta')
export const MEMO_PROGRAM_ID = new PublicKey('MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr')

let devnet: Connection | null = null
let mainnet: Connection | null = null
export const devnetConnection = () => (devnet ??= pollingConfirm(new Connection(DEVNET_RPC, 'confirmed')))
export const mainnetConnection = () => (mainnet ??= pollingConfirm(new Connection(MAINNET_RPC, 'confirmed')))

/** confirmTransaction by polling signature status (about 90 s) instead of a websocket subscription. */
function pollingConfirm(conn: Connection): Connection {
  conn.confirmTransaction = (async (strategy: string | { signature: string }) => {
    const signature = typeof strategy === 'string' ? strategy : strategy.signature
    for (let i = 0; i < 60; i++) {
      const st = (await conn.getSignatureStatuses([signature])).value[0]
      if (st?.err) return { context: { slot: st.slot }, value: { err: st.err } }
      if (st?.confirmationStatus === 'confirmed' || st?.confirmationStatus === 'finalized') return { context: { slot: st.slot }, value: { err: null } }
      await new Promise((r) => setTimeout(r, 1500))
    }
    throw new Error('The transaction was not confirmed in time.')
  }) as Connection['confirmTransaction']
  return conn
}

export { explorerAddress, explorerTx, isSolanaAddress } from './solana-lite'

/**
 * Sends a signed transaction and re-broadcasts it every 2 s until Solana confirms it (mainnet drops transactions that
 * are sent once). Resolves only on confirmation, so the UI never reports a protection that did not land.
 */
export async function sendAndConfirm(conn: Connection, raw: Uint8Array, timeoutMs = 90_000): Promise<string> {
  const sig = await conn.sendRawTransaction(raw, { skipPreflight: false, maxRetries: 0 })
  return waitConfirmed(conn, sig, () => conn.sendRawTransaction(raw, { skipPreflight: true, maxRetries: 0 }), timeoutMs)
}

export async function waitConfirmed(conn: Connection, sig: string, rebroadcast?: () => Promise<unknown>, timeoutMs = 90_000): Promise<string> {
  const t0 = Date.now()
  while (Date.now() - t0 < timeoutMs) {
    const st = (await conn.getSignatureStatuses([sig])).value[0]
    if (st?.err) throw new Error('Solana rejected the transaction. Only the network fee was spent.')
    if (st?.confirmationStatus === 'confirmed' || st?.confirmationStatus === 'finalized') return sig
    await new Promise((r) => setTimeout(r, 2000))
    void rebroadcast?.().catch(() => undefined)
  }
  throw new Error('Solana has not confirmed it yet. Check your wallet before trying again.')
}


export function decodeTransaction(b64: string): VersionedTransaction | Transaction {
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))
  try {
    return VersionedTransaction.deserialize(bytes)
  } catch {
    return Transaction.from(bytes)
  }
}

export async function buildMemoTx(conn: Connection, payer: PublicKey, memo: string): Promise<Transaction> {
  const { blockhash, lastValidBlockHeight } = await conn.getLatestBlockhash('confirmed')
  const tx = new Transaction({ feePayer: payer, blockhash, lastValidBlockHeight })
  tx.add(new TransactionInstruction({ programId: MEMO_PROGRAM_ID, keys: [{ pubkey: payer, isSigner: true, isWritable: false }], data: Buffer.from(memo, 'utf8') }))
  return tx
}

export async function solBalance(conn: Connection, pk: PublicKey): Promise<number> {
  return (await conn.getBalance(pk, 'confirmed')) / LAMPORTS_PER_SOL
}

const DOWNLOAD: Record<string, string> = { Phantom: 'https://phantom.com/download', Solflare: 'https://solflare.com/download' }

export function SolanaProvider({ children }: { children: ReactNode }) {
  // Wallet Standard wallets (Phantom, Solflare, Backpack, ...) register themselves and win over a same-named adapter.
  // Solflare's adapter adds what the extension cannot: its web wallet and the MetaMask Snap when no extension is there.
  // A phone browser with no wallet reaches the Phantom or Solflare app through deeplinks instead.
  const wallets = useMemo(() => (needsDeeplink() ? [new PhantomDeeplinkAdapter(), new SolflareDeeplinkAdapter()] : [new SolflareWalletAdapter()]), [])
  const onError = (e: WalletError, adapter?: Adapter) => {
    if (e?.name === 'WalletNotReadyError') window.open(DOWNLOAD[adapter?.name ?? ''] ?? DOWNLOAD.Solflare, '_blank', 'noopener')
    console.warn('[wallet]', e?.name, e?.message)
  }
  return (
    <ConnectionProvider endpoint={DEVNET_RPC}>
      <WalletProvider wallets={wallets} autoConnect onError={onError}>
        <WalletModalProvider>{children}</WalletModalProvider>
      </WalletProvider>
    </ConnectionProvider>
  )
}
