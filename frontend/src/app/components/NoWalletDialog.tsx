import { ArrowUpRightIcon, DeviceMobileIcon, GlobeSimpleIcon, WalletIcon } from '@phosphor-icons/react'
import type { WalletName } from '@solana/wallet-adapter-base'
import { toast } from 'sonner'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { browseUrl, needsDeeplink } from '@/lib/solflareDeeplink'
import { whenWalletReady } from '@/lib/wallet'
import { useUi } from '../store/ui'
import { iVar } from '../motion/tokens'

const at = (i: number) => iVar(i, { ['--m-delay' as string]: '90ms' })

const INSTALL = [
  { name: 'Solflare', url: 'https://solflare.com/download' },
  { name: 'Phantom', url: 'https://phantom.com/download' },
  { name: 'Backpack', url: 'https://backpack.app/download' },
]

/** Connects Solflare's adapter: the web wallet or MetaMask Snap on desktop, the Solflare app through deeplinks on phones. */
async function connectSolflare() {
  const { wallet } = await whenWalletReady()
  if (wallet.wallet?.adapter.name === 'Solflare') return wallet.connect()
  wallet.select('Solflare' as WalletName)
}

const row =
  'group m-enter m-press flex items-center gap-3 rounded-lg border border-[#2A2724] bg-[#1C1B19] px-3 py-2.5 text-[14px] text-text-light transition-colors hover:border-[#5A4128]'

export function NoWalletDialog() {
  const open = useUi((s) => s.noWalletOpen)
  const setOpen = useUi((s) => s.setNoWallet)
  const phone = needsDeeplink()
  const start = () => {
    setOpen(false)
    connectSolflare().catch((e: unknown) => toast.error(e instanceof Error && e.message ? e.message : 'Solflare did not connect.'))
  }
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="border-[#2A2724] bg-[#161514] sm:max-w-md">
        <div className="m-enter grid size-11 place-items-center rounded-lg bg-[#232120] text-gold-light" style={at(0)}>
          <WalletIcon className="size-5" />
        </div>
        <DialogTitle className="font-display text-[26px] leading-tight font-normal text-text-light">{phone ? 'Sign with Solflare' : 'No Solana wallet found'}</DialogTitle>
        <DialogDescription className="text-[13.5px] text-text-dim">
          {phone
            ? 'Open Sidereon inside the Solflare app, or stay here and let Solflare sign for you.'
            : 'Use Solflare right in the browser, no install. Or install a wallet, refresh, and connect.'}
        </DialogDescription>
        <div className="flex flex-col gap-2 pt-1">
          {phone ? (
            <>
              <a href={browseUrl()} style={at(1)} className={`${row} border-[#5A4128] bg-[#221C15]`}>
                <img src="/assets/venues/solflare.webp" alt="" className="size-7 rounded-md" />
                <span className="flex-1">Open in Solflare</span>
                <ArrowUpRightIcon className="size-4 text-gold-light" />
              </a>
              <button type="button" onClick={start} style={at(2)} className={`${row} text-left`}>
                <DeviceMobileIcon className="size-7 p-1 text-gold-light" />
                <span className="flex-1">Stay here, sign in the app</span>
              </button>
            </>
          ) : (
            <button type="button" onClick={start} style={at(1)} className={`${row} border-[#5A4128] bg-[#221C15] text-left`}>
              <img src="/assets/venues/solflare.webp" alt="" className="size-7 rounded-md" />
              <span className="flex flex-1 flex-col">
                <span>Use Solflare in the browser</span>
                <span className="text-[11.5px] text-text-dim">No install · works with MetaMask too</span>
              </span>
              <GlobeSimpleIcon className="size-4 text-gold-light" />
            </button>
          )}
          {INSTALL.map((w, i) => (
            <a key={w.name} href={w.url} target="_blank" rel="noreferrer" style={at(i + 3)} className={row}>
              <img src={`/assets/venues/${w.name.toLowerCase()}.webp`} alt="" className="size-7 rounded-md" />
              <span className="flex-1">Install {w.name}</span>
              <ArrowUpRightIcon className="size-4 text-text-dim transition-[translate,color] duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)] group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-text-light" />
            </a>
          ))}
        </div>
        {!phone && <p className="text-[12px] text-text-dim">Or paste any address in Accounts to watch it read-only.</p>}
      </DialogContent>
    </Dialog>
  )
}
