import { useWallet } from '@solana/wallet-adapter-react'
import { useWalletModal } from '@solana/wallet-adapter-react-ui'
import { ArrowSquareOutIcon, ArrowUpRightIcon, CopyIcon, SignOutIcon, WalletIcon } from '@phosphor-icons/react'
import { WalletReadyState } from '@solana/wallet-adapter-base'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { useUi } from '../store/ui'
import { toast } from 'sonner'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { shortAddress } from '@/lib/format'
import { explorerAddress } from '@/lib/solana'
import { cn } from '@/lib/utils'

/** Opens the wallet picker, or a friendly install prompt when no Solana wallet is in the browser. */
export function useConnectWallet() {
  const { wallets } = useWallet()
  const { setVisible } = useWalletModal()
  const setNoWallet = useUi((s) => s.setNoWallet)
  return () => {
    const ready = wallets.some((w) => w.readyState === WalletReadyState.Installed || w.readyState === WalletReadyState.Loadable)
    if (ready) setVisible(true)
    else setNoWallet(true)
  }
}

const INSTALL = [
  { name: 'Phantom', url: 'https://phantom.com/download' },
  { name: 'Solflare', url: 'https://solflare.com/download' },
  { name: 'Backpack', url: 'https://backpack.app/download' },
]

export function NoWalletDialog() {
  const open = useUi((s) => s.noWalletOpen)
  const setOpen = useUi((s) => s.setNoWallet)
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="border-[#2A2724] bg-[#161514] sm:max-w-md">
        <div className="grid size-11 place-items-center rounded-lg bg-[#232120] text-gold-light">
          <WalletIcon className="size-5" />
        </div>
        <DialogTitle className="font-display text-[26px] leading-tight font-normal text-text-light">No Solana wallet found</DialogTitle>
        <DialogDescription className="text-[13.5px] text-text-dim">
          Signing a hedge or a risk receipt needs a browser wallet. Install one, refresh this page, and connect — or paste any address in Accounts to watch it read-only.
        </DialogDescription>
        <div className="flex flex-col gap-2 pt-1">
          {INSTALL.map((w) => (
            <a key={w.name} href={w.url} target="_blank" rel="noreferrer" className="flex items-center gap-3 rounded-lg border border-[#2A2724] bg-[#1C1B19] px-3 py-2.5 text-[14px] text-text-light transition-colors hover:border-[#5A4128]">
              <img src={`/assets/venues/${w.name.toLowerCase()}.webp`} alt="" className="size-7 rounded-md" />
              <span className="flex-1">Install {w.name}</span> <ArrowUpRightIcon className="size-4 text-text-dim" />
            </a>
          ))}
        </div>
        <p className="text-[12px] text-text-dim">On a phone? Open this page in the browser inside the Phantom or Solflare app and it connects the same way.</p>
      </DialogContent>
    </Dialog>
  )
}

export function WalletButton({ className, compact }: { className?: string; compact?: boolean }) {
  const { publicKey, connected, connecting, disconnect, wallet } = useWallet()
  const { setVisible } = useWalletModal()
  const connectWallet = useConnectWallet()
  const base = 'inline-flex h-9 items-center gap-2 rounded-lg border border-[#34312E] bg-[#2A2826] px-2.5 text-[#D6D1C9] transition-colors hover:bg-[#33302D] hover:text-text-light disabled:opacity-60'

  if (!connected || !publicKey) {
    return (
      <button className={cn(base, className)} onClick={connectWallet} disabled={connecting}>
        <WalletIcon className="size-4 text-gold-light" />
        {!compact && <span className="pr-1 text-[13px] font-medium">{connecting ? 'Connecting…' : 'Connect wallet'}</span>}
      </button>
    )
  }
  const addr = publicKey.toBase58()
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button className={cn(base, className)}>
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
