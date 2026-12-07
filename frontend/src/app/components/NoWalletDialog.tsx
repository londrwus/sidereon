import { ArrowUpRightIcon, DeviceMobileIcon, GlobeSimpleIcon, WalletIcon } from '@phosphor-icons/react'
import type { WalletName } from '@solana/wallet-adapter-base'
import { toast } from 'sonner'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { browseUrl, needsDeeplink, type DeeplinkWallet } from '@/lib/walletDeeplink'
import { whenWalletReady } from '@/lib/wallet'
import { useUi } from '../store/ui'
import { iVar } from '../motion/tokens'

const at = (i: number) => iVar(i, { ['--m-delay' as string]: '90ms' })

const INSTALL = [
  { name: 'Phantom', url: 'https://phantom.com/download' },
  { name: 'Solflare', url: 'https://solflare.com/download' },
  { name: 'Backpack', url: 'https://backpack.app/download' },
]

const PHONE_WALLETS: { id: DeeplinkWallet; name: string }[] = [
  { id: 'phantom', name: 'Phantom' },
  { id: 'solflare', name: 'Solflare' },
]

/**
 * Connects a wallet adapter by name: on phones the Phantom or Solflare app through deeplinks, on desktop Solflare's
 * web wallet or MetaMask Snap.
 */
async function connectWith(name: string) {
  const { wallet } = await whenWalletReady()
  if (wallet.wallet?.adapter.name === name) return wallet.connect()
  wallet.select(name as WalletName)
}

const row =
  'group m-enter m-press flex items-center gap-3 rounded-lg border border-[#2A2724] bg-[#1C1B19] px-3 py-2.5 text-[14px] text-text-light transition-colors hover:border-[#5A4128]'

export function NoWalletDialog() {
  const open = useUi((s) => s.noWalletOpen)
  const setOpen = useUi((s) => s.setNoWallet)
  const phone = needsDeeplink()
  const start = (name: string) => {
    setOpen(false)
    connectWith(name).catch((e: unknown) => toast.error(e instanceof Error && e.message ? e.message : `${name} did not connect.`))
  }
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="border-[#2A2724] bg-[#161514] sm:max-w-md">
        <div className="m-enter grid size-11 place-items-center rounded-lg bg-[#232120] text-gold-light" style={at(0)}>
          <WalletIcon className="size-5" />
        </div>
        <DialogTitle className="font-display text-[26px] leading-tight font-normal text-text-light">{phone ? 'Sign with your wallet app' : 'No Solana wallet found'}</DialogTitle>
        <DialogDescription className="text-[13.5px] text-text-dim">
          {phone
            ? 'Open Sidereon inside Phantom or Solflare, or stay here and let the app sign for you.'
            : 'Use Solflare right in the browser, no install. Or install a wallet, refresh, and connect.'}
        </DialogDescription>
        <div className="flex flex-col gap-2 pt-1">
          {phone ? (
            <>
              {PHONE_WALLETS.map((w, i) => (
                <a key={w.id} href={browseUrl(w.id)} style={at(i + 1)} className={`${row} border-[#5A4128] bg-[#221C15]`}>
                  <img src={`/assets/venues/${w.id}.webp`} alt="" className="size-7 rounded-md" />
                  <span className="flex-1">Open in {w.name}</span>
                  <ArrowUpRightIcon className="size-4 text-gold-light" />
                </a>
              ))}
              {PHONE_WALLETS.map((w, i) => (
                <button key={w.id} type="button" onClick={() => start(w.name)} style={at(i + 3)} className={`${row} text-left`}>
                  <DeviceMobileIcon className="size-7 p-1 text-gold-light" />
                  <span className="flex-1">Stay here, sign in {w.name}</span>
                </button>
              ))}
            </>
          ) : (
            <button type="button" onClick={() => start('Solflare')} style={at(1)} className={`${row} border-[#5A4128] bg-[#221C15] text-left`}>
              <img src="/assets/venues/solflare.webp" alt="" className="size-7 rounded-md" />
              <span className="flex flex-1 flex-col">
                <span>Use Solflare in the browser</span>
                <span className="text-[11.5px] text-text-dim">No install · works with MetaMask too</span>
              </span>
              <GlobeSimpleIcon className="size-4 text-gold-light" />
            </button>
          )}
          {!phone && INSTALL.map((w, i) => (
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
