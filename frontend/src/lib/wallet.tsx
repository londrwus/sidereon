// Wallet state for the app shell without the wallet runtime on the critical path. The real providers
// (wallet-adapter + web3.js, ~130 KB gz) load in their own chunk a few seconds after the first data, or on the
// first wallet intent (hover/focus/click on Connect), and mirror their context values into this store. Shell components read the store; lazily loaded
// code that calls the adapter's own useWallet() is wrapped in <AdapterContexts> (lib/wallet-runtime).
import { lazy, Suspense } from 'react'
import { create } from 'zustand'
import type { WalletContextState } from '@solana/wallet-adapter-react'
import type { WalletModalContextState } from '@solana/wallet-adapter-react-ui'

interface WalletBridge {
  requested: boolean
  ready: boolean
  wallet: WalletContextState
  modal: WalletModalContextState
}

const notReady = () => Promise.reject(new Error('The wallet is still loading. Try again in a moment.'))

const IDLE_WALLET: WalletContextState = {
  autoConnect: false,
  wallets: [],
  wallet: null,
  publicKey: null,
  connecting: false,
  connected: false,
  disconnecting: false,
  select: () => requestWalletRuntime(),
  connect: notReady,
  disconnect: async () => undefined,
  sendTransaction: notReady,
  signTransaction: undefined,
  signAllTransactions: undefined,
  signMessage: undefined,
  signIn: undefined,
}

const IDLE_MODAL: WalletModalContextState = {
  visible: false,
  setVisible: (open) => {
    if (open) void whenWalletReady().then((b) => b.modal.setVisible(true))
  },
}

export const useWalletBridge = create<WalletBridge>(() => ({
  requested: false,
  ready: false,
  wallet: IDLE_WALLET,
  modal: IDLE_MODAL,
}))

export function requestWalletRuntime() {
  if (!useWalletBridge.getState().requested) useWalletBridge.setState({ requested: true })
}

/** Resolves with the live wallet state once the runtime has mounted (loading it if needed). */
export function whenWalletReady(): Promise<WalletBridge> {
  const now = useWalletBridge.getState()
  if (now.ready) return Promise.resolve(now)
  requestWalletRuntime()
  return new Promise((resolve) => {
    const off = useWalletBridge.subscribe((s) => {
      if (s.ready) {
        off()
        resolve(s)
      }
    })
  })
}

/**
 * Phantom signs and broadcasts itself (Wallet Standard signAndSendTransaction), so its simulation and transaction
 * guard see the send. Not on localhost, where the wallet cannot map the RPC relay to a chain.
 */
export function walletSends(adapter: { name: string } | null | undefined, endpoint: string): boolean {
  const features = (adapter as { wallet?: { features?: Record<string, unknown> } } | null | undefined)?.wallet?.features
  return adapter?.name === 'Phantom' && !!features?.['solana:signAndSendTransaction'] && !/\blocalhost\b|\b127\.0\.0\.1\b/.test(endpoint)
}

/** Drop-in for the adapter's useWallet() in shell components. */
export const useWallet = () => useWalletBridge((s) => s.wallet)
/** Drop-in for the adapter's useWalletModal() in shell components. */
export const useWalletModal = () => useWalletBridge((s) => s.modal)

const Runtime = lazy(() => import('./wallet-runtime'))

let scheduled = false
/**
 * Loads the wallet runtime `delayMs` after `after` settles (the app passes "first data has arrived"), so web3.js
 * never competes with the first API calls. Wallet intent (hover/focus on a Connect control, see
 * requestWalletRuntime) loads it sooner.
 */
export function scheduleWalletRuntime(after: Promise<unknown>, delayMs = 3000) {
  if (scheduled) return
  scheduled = true
  void after.then(() => {
    if (useWalletBridge.getState().requested) return
    const w = window as Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number }
    setTimeout(() => (w.requestIdleCallback ? w.requestIdleCallback(requestWalletRuntime, { timeout: 2000 }) : requestWalletRuntime()), delayMs)
  })
}

/** Mount once near the root. Renders the wallet runtime once something has requested it. */
export function WalletRuntimeHost() {
  const requested = useWalletBridge((s) => s.requested)
  if (!requested) return null
  return (
    <Suspense fallback={null}>
      <Runtime />
    </Suspense>
  )
}
