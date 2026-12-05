import { ArrowUpRightIcon, WalletIcon } from '@phosphor-icons/react'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { useUi } from '../store/ui'
import { iVar } from '../motion/tokens'

const at = (i: number) => iVar(i, { ['--m-delay' as string]: '90ms' })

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
        <div className="m-enter grid size-11 place-items-center rounded-lg bg-[#232120] text-gold-light" style={at(0)}>
          <WalletIcon className="size-5" />
        </div>
        <DialogTitle className="font-display text-[26px] leading-tight font-normal text-text-light">No Solana wallet found</DialogTitle>
        <DialogDescription className="text-[13.5px] text-text-dim">
          Signing a hedge or a risk receipt needs a browser wallet. Install one, refresh this page, and connect — or paste any address in Accounts to watch it read-only.
        </DialogDescription>
        <div className="flex flex-col gap-2 pt-1">
          {INSTALL.map((w, i) => (
            <a
              key={w.name}
              href={w.url}
              target="_blank"
              rel="noreferrer"
              style={at(i + 1)}
              className="group m-enter m-press flex items-center gap-3 rounded-lg border border-[#2A2724] bg-[#1C1B19] px-3 py-2.5 text-[14px] text-text-light transition-colors hover:border-[#5A4128]"
            >
              <img src={`/assets/venues/${w.name.toLowerCase()}.webp`} alt="" className="size-7 rounded-md" />
              <span className="flex-1">Install {w.name}</span> <ArrowUpRightIcon className="size-4 text-text-dim transition-[translate,color] duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)] group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-text-light" />
            </a>
          ))}
        </div>
        <p className="text-[12px] text-text-dim">On a phone? Open this page in the browser inside the Phantom or Solflare app and it connects the same way.</p>
      </DialogContent>
    </Dialog>
  )
}
