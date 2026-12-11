// Platform v4 header wallet chip (Pen lxcHa "Wallet"): wallet logo + short address when connected, icon only when not.
// Same behaviour as WalletButton (lazy runtime, no-wallet prompt, copy / explorer / alerts / change / disconnect).
import { useState } from 'react'
import { ArrowSquareOutIcon, BellRingingIcon, ChartPieSliceIcon, CopyIcon, SignOutIcon, WalletIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { shortAddress } from '@/lib/format'
import { explorerAddress } from '@/lib/solana-lite'
import { requestWalletRuntime, useWallet, useWalletModal } from '@/lib/wallet'
import { cn } from '@/lib/utils'
import { Orbit } from '../../motion/Loader'
import { useSolflareAlerts } from '../SolflareAlerts'
import { armWalletAccount, useAddWalletOnConnect, useAddWalletToPortfolio, useConnectWallet, useDisconnectWallet, useWalletNotInPortfolio } from '../WalletButton'
import { headerIconBtn } from './BellPopover'

export function WalletChip({ className }: { className?: string }) {
  const { publicKey, connected, connecting, wallet } = useWallet()
  const disconnect = useDisconnectWallet()
  const { setVisible } = useWalletModal()
  const connectWallet = useConnectWallet()
  const openAlerts = useSolflareAlerts((s) => s.setOpen)
  const [opening, setOpening] = useState(false)
  useAddWalletOnConnect()
  const addToPortfolio = useAddWalletToPortfolio()
  const notInPortfolio = useWalletNotInPortfolio(connected && publicKey ? publicKey.toBase58() : null)

  if (!connected || !publicKey) {
    const busy = connecting || opening
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            aria-label={connecting ? 'Connecting wallet' : 'Connect wallet'}
            className={cn(headerIconBtn, 'disabled:opacity-60', className)}
            onClick={() => {
              setOpening(true)
              armWalletAccount()
              void connectWallet().finally(() => setOpening(false))
            }}
            onPointerOver={requestWalletRuntime}
            onFocus={requestWalletRuntime}
            disabled={connecting}
          >
            {busy ? <Orbit size={16} label="Connecting wallet" /> : <WalletIcon className="size-[17px]" />}
          </button>
        </TooltipTrigger>
        <TooltipContent side="bottom" className="text-xs">
          Connect wallet
        </TooltipContent>
      </Tooltip>
    )
  }

  const addr = publicKey.toBase58()
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          className={cn(
            'm-press m-tint m-fade-in inline-flex h-9 shrink-0 items-center gap-2 rounded-lg border border-[#2A2724] bg-[#1D1B19] pr-3 pl-2 text-[#D6D1C9] hover:text-text-light',
            className,
          )}
        >
          {wallet?.adapter.icon ? <img src={wallet.adapter.icon} alt="" className="size-5 rounded-[5px]" /> : <span className="size-2 rounded-full bg-up" />}
          <span className="font-mono text-[12px]">{shortAddress(addr)}</span>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" sideOffset={12} className="w-56 border-[#2E2B27] bg-[#1A1917]">
        <DropdownMenuLabel className="flex items-center gap-2 text-xs text-text-dim">
          {wallet?.adapter.icon && <img src={wallet.adapter.icon} alt="" className="size-4 rounded" />}
          {wallet?.adapter.name ?? 'Wallet'}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        {notInPortfolio && (
          <DropdownMenuItem onSelect={() => addToPortfolio(addr)}>
            <ChartPieSliceIcon /> Analyse this wallet
          </DropdownMenuItem>
        )}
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
        <DropdownMenuItem
          onSelect={() => {
            armWalletAccount()
            setVisible(true)
          }}
        >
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
