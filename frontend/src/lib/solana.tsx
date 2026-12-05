import { Buffer } from 'buffer'
import { useMemo, type ReactNode } from 'react'
import { ConnectionProvider, WalletProvider } from '@solana/wallet-adapter-react'
import { WalletModalProvider } from '@solana/wallet-adapter-react-ui'
import { WalletAdapterNetwork, type WalletError } from '@solana/wallet-adapter-base'
import {
  Connection,
  PublicKey,
  Transaction,
  TransactionInstruction,
  VersionedTransaction,
  clusterApiUrl,
  LAMPORTS_PER_SOL,
} from '@solana/web3.js'
import '@solana/wallet-adapter-react-ui/styles.css'

const g = globalThis as unknown as { Buffer?: typeof Buffer }
if (!g.Buffer) g.Buffer = Buffer

export const DEVNET_RPC: string = import.meta.env.VITE_SOLANA_RPC_DEVNET || clusterApiUrl(WalletAdapterNetwork.Devnet)
export const MAINNET_RPC: string = import.meta.env.VITE_SOLANA_RPC_MAINNET || clusterApiUrl(WalletAdapterNetwork.Mainnet)
export const MEMO_PROGRAM_ID = new PublicKey('MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr')

let devnet: Connection | null = null
let mainnet: Connection | null = null
export const devnetConnection = () => (devnet ??= new Connection(DEVNET_RPC, 'confirmed'))
export const mainnetConnection = () => (mainnet ??= new Connection(MAINNET_RPC, 'confirmed'))

export function explorerTx(sig: string, cluster: 'devnet' | 'mainnet-beta' = 'devnet') {
  return `https://explorer.solana.com/tx/${sig}${cluster === 'devnet' ? '?cluster=devnet' : ''}`
}

export function explorerAddress(addr: string, cluster: 'devnet' | 'mainnet-beta' = 'mainnet-beta') {
  return `https://explorer.solana.com/address/${addr}${cluster === 'devnet' ? '?cluster=devnet' : ''}`
}

export function isSolanaAddress(s: string) {
  if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(s)) return false
  try {
    new PublicKey(s)
    return true
  } catch {
    return false
  }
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

export function SolanaProvider({ children }: { children: ReactNode }) {
  // Wallet Standard wallets (Phantom, Solflare, Backpack, ...) register themselves; no adapters needed.
  const wallets = useMemo(() => [], [])
  const onError = (e: WalletError) => {
    if (e?.name === 'WalletNotReadyError') window.open('https://phantom.com/download', '_blank', 'noopener')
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
