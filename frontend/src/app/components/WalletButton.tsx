import { useState } from 'react'
import { ArrowSquareOutIcon, BellRingingIcon, CopyIcon, SignOutIcon, WalletIcon } from '@phosphor-icons/react'
import { useUi } from '../store/ui'
import { toast } from 'sonner'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { shortAddress } from '@/lib/format'
import { explorerAddress } from '@/lib/solana-lite'
import { requestWalletRuntime, useWallet, useWalletModal, whenWalletReady } from '@/lib/wallet'
import { cn } from '@/lib/utils'
import { Orbit } from '../motion/Loader'
import { useSolflareAlerts } from './SolflareAlerts'
import { useSolflareReturn } from './useSolflareReturn'

/**
 * Opens the wallet picker when a wallet is installed; otherwise the Solflare-first prompt (web wallet, MetaMask Snap,
 * the Solflare app on phones, install links). Solflare's adapter is always "Loadable", so it does not count here.
 */
export function useConnectWallet() {
  const setNoWallet = useUi((s) => s.setNoWallet)
  return () =>
    // The wallet runtime is lazy; the first click loads it (usually already there after idle) and then decides.
    whenWalletReady().then(({ wallet, modal }) => {
      const installed = wallet.wallets.some((w) => {
        const state: string = w.readyState
        return state === 'Installed'
      })
      if (installed) modal.setVisible(true)
      else setNoWallet(true)
    })
}

export function WalletButton({ className, compact }: { className?: string; compact?: boolean }) {
  const { publicKey, connected, connecting, disconnect, wallet } = useWallet()
  const { setVisible } = useWalletModal()
  const connectWallet = useConnectWallet()
  const openAlerts = useSolflareAlerts((s) => s.setOpen)
  useSolflareReturn()
  // While the lazy wallet runtime loads after the first click, the icon becomes the orbit loader.
  const [opening, setOpening] = useState(false)
  const open = () => {
    setOpening(true)
    void connectWallet().finally(() => setOpening(false))
  }
  const base = 'm-press inline-flex h-9 items-center gap-2 rounded-lg border border-[#34312E] bg-[#2A2826] px-2.5 text-[#D6D1C9] transition-colors hover:bg-[#33302D] hover:text-text-light disabled:opacity-60'

  if (!connected || !publicKey) {
    return (
      <button className={cn(base, className)} onClick={open} onPointerOver={requestWalletRuntime} onFocus={requestWalletRuntime} disabled={connecting}>
        {connecting || opening ? <Orbit size={16} label="Connecting wallet" /> : <WalletIcon className="size-4 text-gold-light" />}
        {!compact && <span className="pr-1 text-[13px] font-medium">{connecting ? 'Connecting…' : 'Connect wallet'}</span>}
      </button>
    )
  }
  const addr = publicKey.toBase58()
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button className={cn(base, 'm-fade-in', className)}>
          {wallet?.adapter.icon ? (
            <img src={wallet.adapter.icon} alt="" className="size-[22px] rounded-md" />
          ) : (
            <span className="size-2 rounded-full bg-up" />
          )}
          <span className="pr-1 font-mono text-xs tracking-wide">{shortAddress(addr)}</span>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuLabel className="flex items-center gap-2 text-xs text-text-dim">
          {wallet?.adapter.icon && <img src={wallet.adapter.icon} alt="" className="size-4 rounded" />}
          {wallet?.adapter.name ?? 'Wallet'}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          onSelect={() => {
            void navigator.clipboard.writeText(addr)
            toast.success('Address copied')
          }}
        >
          <CopyIcon /> Copy address
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => window.open(explorerAddress(addr), '_blank', 'noopener')}>
          <ArrowSquareOutIcon /> View on explorer
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => openAlerts(true)}>
          <BellRingingIcon /> Alerts in Solflare
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => setVisible(true)}>
          <WalletIcon /> Change wallet
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem variant="destructive" onSelect={() => void disconnect()}>
          <SignOutIcon /> Disconnect
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
