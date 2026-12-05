// The heavy half of lib/wallet: real wallet-adapter providers, loaded lazily by <WalletRuntimeHost>.
import { useLayoutEffect, type ReactNode } from 'react'
import { useWallet as useAdapterWallet, WalletContext } from '@solana/wallet-adapter-react'
import { useWalletModal as useAdapterModal, WalletModalContext } from '@solana/wallet-adapter-react-ui'
import { SolanaProvider } from './solana'
import { requestWalletRuntime, useWallet, useWalletBridge, useWalletModal } from './wallet'

function Bridge() {
  const wallet = useAdapterWallet()
  const modal = useAdapterModal()
  useLayoutEffect(() => {
    useWalletBridge.setState({ wallet, modal, ready: true })
  }, [wallet, modal])
  return null
}

export default function WalletRuntime() {
  return (
    <SolanaProvider>
      <Bridge />
    </SolanaProvider>
  )
}

/**
 * Re-provides the bridged state through the adapter's own contexts, for lazily loaded code that calls
 * `useWallet()` from '@solana/wallet-adapter-react' directly.
 */
export function AdapterContexts({ children }: { children: ReactNode }) {
  const wallet = useWallet()
  const modal = useWalletModal()
  useLayoutEffect(requestWalletRuntime, [])
  return (
    <WalletContext.Provider value={wallet}>
      <WalletModalContext.Provider value={modal}>{children}</WalletModalContext.Provider>
    </WalletContext.Provider>
  )
}
