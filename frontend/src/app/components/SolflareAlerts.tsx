// "Alerts in Solflare": act-tier autopilot alerts delivered to the user's Solflare wallet (Solflare Notifications).
// A compact row (bell popover, Protect's notifications card, wallet menu) opens a dialog with the two steps: subscribe
// inside Solflare, then sign once so Sidereon sends to this wallet.
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { ArrowUpRightIcon, BellRingingIcon, CaretRightIcon, CheckIcon } from '@phosphor-icons/react'
import bs58 from 'bs58'
import { toast } from 'sonner'
import { create } from 'zustand'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { solflareApi, type SolflareStatus } from '@/lib/solflare'
import { browseUrl, needsDeeplink, setDeeplinkContext } from '@/lib/walletDeeplink'
import { useWallet } from '@/lib/wallet'
import { cn } from '@/lib/utils'
import { Orbit } from '../motion'
import { ConnectorLogo } from './connectorMeta'
import { useConnectWallet } from './WalletButton'

interface AlertsState {
  open: boolean
  status: Record<string, SolflareStatus | null | undefined>
  setOpen: (open: boolean) => void
  load: (publicKey: string, force?: boolean) => Promise<void>
  put: (s: SolflareStatus) => void
}

export const useSolflareAlerts = create<AlertsState>((set, get) => ({
  open: false,
  status: {},
  setOpen: (open) => set({ open }),
  load: async (publicKey, force) => {
    if (!force && get().status[publicKey] !== undefined) return
    set((s) => ({ status: { ...s.status, [publicKey]: s.status[publicKey] ?? null } }))
    try {
      const st = await solflareApi.status(publicKey)
      set((s) => ({ status: { ...s.status, [publicKey]: st } }))
    } catch {
      set((s) => ({ status: { ...s.status, [publicKey]: null } }))
    }
  },
  put: (st) => set((s) => ({ status: { ...s.status, [st.public_key]: st } })),
}))

function useAlertStatus() {
  const { publicKey } = useWallet()
  const key = publicKey?.toBase58() ?? null
  const status = useSolflareAlerts((s) => (key ? s.status[key] : undefined))
  const load = useSolflareAlerts((s) => s.load)
  useEffect(() => {
    if (key) void load(key)
  }, [key, load])
  return { key, status }
}

/** One line: Solflare logo, "Alerts in Solflare", ON / OFF. Opens the dialog. */
export function SolflareAlertsRow({ className, onOpen }: { className?: string; onOpen?: () => void }) {
  const { key, status } = useAlertStatus()
  const setOpen = useSolflareAlerts((s) => s.setOpen)
  const on = !!status?.opted_in
  const caption = !key ? 'CONNECT A WALLET' : on ? (status?.subscribed === false ? 'ON · SUBSCRIBE IN SOLFLARE' : 'ON · ONLY WHAT MATTERS') : 'OFF'
  return (
    <button
      type="button"
      onClick={() => {
        onOpen?.()
        setOpen(true)
      }}
      className={cn('m-press flex w-full items-center gap-3 text-left', className)}
    >
      <ConnectorLogo id="solflare" size={28} className="rounded-[7px]" />
      <span className="min-w-0 flex-1">
        <span className="block text-[13px] text-text-light">Alerts in Solflare</span>
        <span className={cn('block font-mono text-[9.5px] tracking-[0.08em]', on ? 'text-up' : 'text-[#8C8880]')}>{caption}</span>
      </span>
      <CaretRightIcon className="size-3.5 text-text-dim" />
    </button>
  )
}

function Step({ n, done, title, children }: { n: number; done: boolean; title: string; children?: ReactNode }) {
  return (
    <li className="flex gap-3">
      <span className={cn('mt-px grid size-5 shrink-0 place-items-center rounded-full font-mono text-[10px]', done ? 'bg-[#1E2A20] text-up' : 'bg-[#232120] text-gold-light')}>
        {done ? <CheckIcon weight="bold" className="size-3" /> : n}
      </span>
      <div className="min-w-0 flex-1">
        <div className={cn('text-[13.5px]', done ? 'text-text-light' : 'text-[#CFC9BF]')}>{title}</div>
        {children && <div className="mt-1.5 text-[12.5px] leading-relaxed text-[#8C8880]">{children}</div>}
      </div>
    </li>
  )
}

/** What an alert looks like in Solflare's notification center. */
function Preview() {
  return (
    <div className="flex items-start gap-3 rounded-[12px] border border-[#2A2724] bg-[#1A1917] p-3">
      <img src="/favicon.svg" alt="" width={32} height={32} className="size-8 rounded-[8px] bg-[#0E0D0C] p-1" />
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline justify-between gap-2">
          <span className="truncate text-[13px] font-medium text-text-light">Fed cut cover is ready</span>
          <span className="shrink-0 font-mono text-[9.5px] text-[#6B6862]">NOW</span>
        </div>
        <p className="mt-0.5 line-clamp-2 text-[12px] leading-snug text-[#A9A49B]">An event that matters for your portfolio crossed its level. Protection is priced and waiting for review.</p>
      </div>
    </div>
  )
}

export function SolflareAlertsDialog() {
  const open = useSolflareAlerts((s) => s.open)
  const setOpen = useSolflareAlerts((s) => s.setOpen)
  const put = useSolflareAlerts((s) => s.put)
  const load = useSolflareAlerts((s) => s.load)
  const { key, status } = useAlertStatus()
  const { signMessage, wallet } = useWallet()
  const connectWallet = useConnectWallet()
  const [busy, setBusy] = useState<'on' | 'off' | 'test' | null>(null)

  useEffect(() => {
    if (open && key) void load(key, true)
  }, [open, key, load])

  const turnOn = useCallback(async () => {
    if (!key || !status) return
    if (!signMessage) return toast.error(`${wallet?.adapter.name ?? 'This wallet'} cannot sign messages.`)
    setBusy('on')
    // a phone signing in the wallet app finishes the opt-in on the page the wallet returns to (useDeeplinkReturn)
    setDeeplinkContext({ kind: 'alerts' })
    try {
      const sig = await signMessage(new TextEncoder().encode(status.message))
      put(await solflareApi.optIn(key, status.message, bs58.encode(sig)))
      toast.success('Alerts go to this wallet now')
    } catch (e) {
      const msg = e instanceof Error ? e.message : ''
      toast.error(/reject|cancel|denied/i.test(msg) ? 'You cancelled the signature.' : msg || 'Could not turn alerts on.')
    } finally {
      setDeeplinkContext(null)
      setBusy(null)
    }
  }, [key, status, signMessage, wallet, put])

  const turnOff = async () => {
    if (!key) return
    setBusy('off')
    try {
      put(await solflareApi.optOut(key))
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not turn alerts off.')
    } finally {
      setBusy(null)
    }
  }

  const test = async () => {
    if (!key) return
    setBusy('test')
    try {
      const r = await solflareApi.test(key)
      if (r.sent) toast.success(r.reason)
      else toast(r.reason)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not send a test.')
    } finally {
      setBusy(null)
    }
  }

  const subscribed = status?.subscribed === true
  const muted = subscribed && status?.transactional === false
  const mobile = needsDeeplink()

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="m-pop max-h-[calc(100dvh-2rem)] gap-0 overflow-y-auto border border-[#2A2724] bg-[#161514] p-0 sm:max-w-[440px]">
        <div className="flex items-start gap-3.5 px-5 pt-5 sm:px-6 sm:pt-6">
          <ConnectorLogo id="solflare" size={44} />
          <div className="min-w-0 flex-1 pt-0.5">
            <DialogTitle className="font-display text-[24px] leading-none font-normal text-text-light">Alerts in Solflare</DialogTitle>
            <DialogDescription className="mt-2 text-[12.5px] text-text-dim">Only when an event crosses a level that matters for you.</DialogDescription>
          </div>
        </div>

        <div className="flex flex-col gap-5 px-5 py-5 sm:px-6">
          <Preview />
          {!key ? (
            <button type="button" className="btn btn-md btn-accent" onClick={() => void connectWallet()}>
              Connect a wallet
            </button>
          ) : (
            <ol className="flex flex-col gap-4">
              <Step n={1} done={subscribed && !muted} title={subscribed ? (muted ? 'Transaction alerts are muted in Solflare' : 'Subscribed in Solflare') : 'Subscribe in Solflare'}>
                {!subscribed && (
                  <>
                    Open Solflare on this site and accept Sidereon’s notifications. Solflare asks you to sign; nothing is sent on-chain.
                    {mobile && (
                      <a href={browseUrl('solflare')} className="mt-2 flex w-fit items-center gap-1.5 text-gold-light hover:underline">
                        Open in Solflare <ArrowUpRightIcon className="size-3" />
                      </a>
                    )}
                  </>
                )}
                {muted && 'Turn on “Transactional” for Sidereon in Solflare → Settings → Notifications.'}
                {status && status.subscribed === null && <span className="block pt-1 text-[11.5px]">Solflare did not answer just now.</span>}
              </Step>
              <Step n={2} done={!!status?.opted_in} title={status?.opted_in ? 'Sidereon sends to this wallet' : 'Send alerts to this wallet'}>
                {!status?.opted_in && 'One free signature proves it is your wallet. No transaction.'}
              </Step>
            </ol>
          )}
          {status && !status.configured && <p className="text-[11.5px] text-[#6B6862]">Sending is not switched on for this server yet.</p>}
          <p className="text-[11.5px] text-[#6B6862]">Manage or stop them anytime in Solflare → Settings → Notifications.</p>
        </div>

        {key && (
          <div className="flex items-center gap-2 border-t border-[#211F1D] px-5 py-4 sm:px-6">
            {status?.opted_in ? (
              <>
                <button type="button" onClick={() => void turnOff()} disabled={!!busy} className="btn btn-md btn-secondary mr-auto">
                  {busy === 'off' && <Orbit className="text-current" label="Turning off" />}
                  Turn off
                </button>
                {status.configured && (
                  <button type="button" onClick={() => void test()} disabled={!!busy} className="btn btn-md btn-accent">
                    {busy === 'test' ? <Orbit className="text-current" label="Sending" /> : <BellRingingIcon className="size-4" />}
                    Send a test
                  </button>
                )}
              </>
            ) : (
              <button type="button" onClick={() => void turnOn()} disabled={!!busy || !status} className="btn btn-md btn-accent flex-1">
                {busy === 'on' ? <Orbit className="text-current" label="Waiting for signature" /> : <BellRingingIcon className="size-4" />}
                Get alerts in Solflare
              </button>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}

export default SolflareAlertsDialog
