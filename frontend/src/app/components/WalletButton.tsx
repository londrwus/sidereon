import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowSquareOutIcon, BellRingingIcon, CopyIcon, SignOutIcon, WalletIcon } from '@phosphor-icons/react'
import { useUi } from '../store/ui'
import { usePortfolio } from '../store/portfolio'
import { toast } from 'sonner'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { shortAddress } from '@/lib/format'
import { explorerAddress } from '@/lib/solana-lite'
import { requestWalletRuntime, useWallet, useWalletModal, whenWalletReady } from '@/lib/wallet'
import { DEEPLINK_WALLETS, disconnectViaDeeplink, needsDeeplink, type DeeplinkWallet } from '@/lib/walletDeeplink'
import { cn } from '@/lib/utils'
import { Orbit } from '../motion/Loader'
import { useSolflareAlerts } from './SolflareAlerts'
import { useDeeplinkReturn } from './useDeeplinkReturn'

/**
 * Opens the wallet picker when a wallet is installed; otherwise the no-wallet prompt (Phantom or Solflare app on phones,
 * Solflare's web wallet or MetaMask Snap on desktop, install links). Loadable adapters do not count as installed here.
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

/**
 * Connecting from the header (or "Change wallet") also adds the wallet to the user's portfolio, so the app analyses
 * it; a demo is left for the user's own portfolio. Arm before opening the picker; useAddWalletOnConnect does the rest.
 * Wallets reconnecting by themselves on page load are not added (the flag is only armed by a click).
 */
let addNextWallet = false
export const armWalletAccount = () => {
  addNextWallet = true
}

/** True when the connected wallet is not yet one of the user's own accounts (or a demo is showing). */
export function useWalletNotInPortfolio(address: string | null) {
  return usePortfolio((s) => !!address && (s.isDemo || !s.portfolio?.accounts.some((a) => a.provider === 'solana' && a.address === address)))
}

export function useAddWalletToPortfolio() {
  const navigate = useNavigate()
  const { wallet } = useWallet()
  return (address: string) =>
    void usePortfolio
      .getState()
      .connect({ provider: 'solana', address, label: wallet?.adapter.name ?? 'Solana wallet' })
      .then((a) => a && navigate('/app'))
}

/** Mount once in the header: adds a wallet the user just connected there to their portfolio. */
export function useAddWalletOnConnect() {
  const { connected, publicKey } = useWallet()
  const add = useAddWalletToPortfolio()
  const address = connected && publicKey ? publicKey.toBase58() : null
  const missing = useWalletNotInPortfolio(address)
  useEffect(() => {
    if (!address || !addNextWallet) return
    addNextWallet = false
    if (missing) add(address)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [address])
}

/** Disconnects; a phone linked through deeplinks also ends the session inside the wallet app (a round trip). */
export function useDisconnectWallet() {
  const { disconnect, wallet } = useWallet()
  return () => {
    const linked = (Object.keys(DEEPLINK_WALLETS) as DeeplinkWallet[]).find((k) => DEEPLINK_WALLETS[k].name === wallet?.adapter.name)
    if (linked && needsDeeplink()) disconnectViaDeeplink(linked)
    void disconnect()
  }
}

export function WalletButton({ className, compact }: { className?: string; compact?: boolean }) {
  const { publicKey, connected, connecting, wallet } = useWallet()
  const { setVisible } = useWalletModal()
  const connectWallet = useConnectWallet()
  const disconnect = useDisconnectWallet()
  const openAlerts = useSolflareAlerts((s) => s.setOpen)
  useDeeplinkReturn()
  useAddWalletOnConnect()
  // While the lazy wallet runtime loads after the first click, the icon becomes the orbit loader.
  const [opening, setOpening] = useState(false)
  const open = () => {
    setOpening(true)
    armWalletAccount()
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
        <DropdownMenuItem variant="destructive" onSelect={disconnect}>
          <SignOutIcon /> Disconnect
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
