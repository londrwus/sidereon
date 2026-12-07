// "Alerts in Telegram / WhatsApp": the autopilot messages the user's own chat app when something matters, and the
// chat can ask the analyst. A compact row (bell popover, Protect's notifications card) opens a dialog: pick a chat app,
// tap Start (or scan the code on desktop), done. Linking is a one-time code the chat sends back to our bot.
import { useEffect, useState } from 'react'
import { BellRingingIcon, CaretRightIcon, CheckIcon, TelegramLogoIcon, WhatsappLogoIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { create } from 'zustand'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { notifyApi, type ChannelStatus, type ChatChannel, type ChatStatus, type LinkCode } from '@/lib/notify'
import { cn } from '@/lib/utils'
import { Orbit } from '../motion'
import { QrCode } from './ShareProtection'

const META: Record<ChatChannel, { name: string; color: string; Icon: typeof TelegramLogoIcon; action: string }> = {
  telegram: { name: 'Telegram', color: '#2AABEE', Icon: TelegramLogoIcon, action: 'Tap Start in Telegram' },
  whatsapp: { name: 'WhatsApp', color: '#25D366', Icon: WhatsappLogoIcon, action: 'Press send in WhatsApp' },
}
const POLL_MS = 2000

interface ChatAlertsState {
  open: boolean
  status: ChatStatus | null | undefined
  setOpen: (open: boolean) => void
  load: (force?: boolean) => Promise<void>
  put: (s: ChatStatus) => void
}

export const useChatAlerts = create<ChatAlertsState>((set, get) => ({
  open: false,
  status: undefined,
  setOpen: (open) => set({ open }),
  load: async (force) => {
    if (!force && get().status !== undefined) return
    try {
      set({ status: await notifyApi.status() })
    } catch {
      if (get().status === undefined) set({ status: null })
    }
  },
  put: (status) => set({ status }),
}))

function useChatStatus() {
  const status = useChatAlerts((s) => s.status)
  const load = useChatAlerts((s) => s.load)
  useEffect(() => {
    void load()
  }, [load])
  return status
}

function Logo({ channel, size = 28 }: { channel: ChatChannel; size?: number }) {
  const { color, Icon } = META[channel]
  return (
    <span className="grid shrink-0 place-items-center rounded-full" style={{ width: size, height: size, background: color }}>
      <Icon weight="fill" className="text-white" style={{ width: size * 0.58, height: size * 0.58 }} />
    </span>
  )
}

/** One line: both logos, "Alerts in Telegram / WhatsApp", ON / OFF. Opens the dialog. */
export function ChatAlertsRow({ className, onOpen }: { className?: string; onOpen?: () => void }) {
  const status = useChatStatus()
  const setOpen = useChatAlerts((s) => s.setOpen)
  const linked = status ? (['telegram', 'whatsapp'] as const).filter((c) => status[c].linked) : []
  const caption = linked.length ? `ON · ${linked.map((c) => META[c].name.toUpperCase()).join(' + ')}` : 'OFF'
  return (
    <button
      type="button"
      onClick={() => {
        onOpen?.()
        setOpen(true)
      }}
      className={cn('m-press flex w-full items-center gap-3 text-left', className)}
    >
      <span className="relative h-7 w-[42px] shrink-0">
        <span className="absolute left-0 rounded-full ring-2 ring-[#161514]">
          <Logo channel="telegram" />
        </span>
        <span className="absolute left-[14px] rounded-full ring-2 ring-[#161514]">
          <Logo channel="whatsapp" />
        </span>
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-[13px] text-text-light">Alerts in Telegram / WhatsApp</span>
        <span className={cn('block font-mono text-[9.5px] tracking-[0.08em]', linked.length ? 'text-up' : 'text-[#8C8880]')}>{caption}</span>
      </span>
      <CaretRightIcon className="size-3.5 text-text-dim" />
    </button>
  )
}

/** What an alert looks like in the chat. */
function Preview() {
  return (
    <div className="flex flex-col gap-1.5 rounded-[12px] border border-[#2A2724] bg-[#1A1917] p-3">
      <div className="max-w-[88%] self-start rounded-[12px] rounded-tl-[4px] bg-[#232120] px-3 py-2">
        <div className="text-[13px] font-medium text-text-light">🛡 Fed cut cover is ready</div>
        <p className="mt-0.5 text-[12px] leading-snug text-[#A9A49B]">Protection is priced and waiting for your review. Pay $12 → get $40.</p>
        <div className="mt-2 rounded-[7px] bg-[#2C2A27] py-1.5 text-center text-[12px] text-gold-light">Review</div>
      </div>
      <div className="max-w-[70%] self-end rounded-[12px] rounded-tr-[4px] bg-[#2A2219] px-3 py-2 text-[12.5px] text-text-light">What is my biggest risk?</div>
    </div>
  )
}

function ChannelCard({ st, pending, onLink, onTest, onOff, busy }: {
  st: ChannelStatus
  pending: LinkCode | null
  onLink: () => void
  onTest: () => void
  onOff: () => void
  busy: string | null
}) {
  const m = META[st.channel]
  const caption = st.linked ? `LINKED${st.name ? ` · ${st.name.toUpperCase()}` : ''}` : !st.configured ? 'NOT SET UP ON THIS SERVER' : pending ? 'WAITING FOR YOU' : 'OFF'
  return (
    <div className="flex flex-col gap-3 rounded-[12px] border border-[#2A2724] bg-[#1A1917] p-3.5">
      <div className="flex items-center gap-3">
        <Logo channel={st.channel} size={34} />
        <span className="min-w-0 flex-1">
          <span className="block text-[14px] text-text-light">{m.name}</span>
          <span className={cn('block font-mono text-[9.5px] tracking-[0.08em]', st.linked ? 'text-up' : 'text-[#8C8880]')}>{caption}</span>
        </span>
        {st.linked ? (
          <CheckIcon weight="bold" className="size-4 text-up" />
        ) : (
          st.configured &&
          !pending && (
            <button type="button" onClick={onLink} disabled={!!busy} className="btn btn-sm btn-accent">
              {busy === `link:${st.channel}` && <Orbit className="text-current" label="Opening" />}
              Connect
            </button>
          )
        )}
      </div>
      {pending && !st.linked && (
        <div className="flex items-center gap-3.5">
          {pending.url && <QrCode text={pending.url} label={`${m.name} link QR code`} className="hidden size-[96px] shrink-0 rounded-[6px] sm:block" />}
          <div className="min-w-0 flex-1 text-[12.5px] leading-relaxed text-[#8C8880]">
            <div className="flex items-center gap-2 text-[13px] text-[#CFC9BF]">
              <Orbit className="text-gold-light" label="Waiting" /> {m.action}
            </div>
            <span className="hidden sm:inline">Or scan with your phone. </span>
            {pending.url && (
              <a href={pending.url} target="_blank" rel="noreferrer" className="text-gold-light hover:underline">
                Open {m.name}
              </a>
            )}
            <div className="mt-1 font-mono text-[10px] tracking-[0.08em] text-[#6B6862]">CODE {pending.code}</div>
          </div>
        </div>
      )}
      {st.linked && (
        <div className="flex items-center gap-2">
          <button type="button" onClick={onOff} disabled={!!busy} className="btn btn-sm btn-secondary mr-auto">
            {busy === `off:${st.channel}` && <Orbit className="text-current" label="Turning off" />}
            Turn off
          </button>
          <button type="button" onClick={onTest} disabled={!!busy} className="btn btn-sm btn-secondary">
            {busy === `test:${st.channel}` ? <Orbit className="text-current" label="Sending" /> : <BellRingingIcon className="size-3.5" />}
            Send a test
          </button>
        </div>
      )}
    </div>
  )
}

export function ChatAlertsDialog() {
  const open = useChatAlerts((s) => s.open)
  const setOpen = useChatAlerts((s) => s.setOpen)
  const put = useChatAlerts((s) => s.put)
  const load = useChatAlerts((s) => s.load)
  const status = useChatAlerts((s) => s.status)
  const [pending, setPending] = useState<Partial<Record<ChatChannel, LinkCode>>>({})
  const [busy, setBusy] = useState<string | null>(null)

  useEffect(() => {
    if (open) void load(true)
  }, [open, load])

  // While a link code is out, watch for the chat to send it back.
  const waiting = (['telegram', 'whatsapp'] as const).filter((c) => pending[c] && !status?.[c].linked)
  useEffect(() => {
    if (!open || !waiting.length) return
    const id = window.setInterval(async () => {
      const before = useChatAlerts.getState().status
      await load(true)
      const now = useChatAlerts.getState().status
      for (const c of waiting) {
        if (now?.[c].linked && !before?.[c].linked) {
          toast.success(`${META[c].name} is linked. Alerts go there now.`)
          setPending((p) => ({ ...p, [c]: undefined }))
        } else if (pending[c] && Date.parse(pending[c]!.expires_at) < Date.now()) {
          setPending((p) => ({ ...p, [c]: undefined }))
        }
      }
    }, POLL_MS)
    return () => window.clearInterval(id)
  }, [open, waiting.join(','), load, pending])

  const run = async (key: string, fn: () => Promise<void>) => {
    setBusy(key)
    try {
      await fn()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Something went wrong.')
    } finally {
      setBusy(null)
    }
  }

  const link = (c: ChatChannel) =>
    run(`link:${c}`, async () => {
      const code = await notifyApi.link(c)
      setPending((p) => ({ ...p, [c]: code }))
      if (code.url && window.matchMedia('(pointer: coarse)').matches) window.open(code.url, '_blank', 'noopener')
    })
  const off = (c: ChatChannel) => run(`off:${c}`, async () => put(await notifyApi.unlink(c)))
  const test = (c: ChatChannel) =>
    run(`test:${c}`, async () => {
      const r = await notifyApi.test(c)
      if (r.sent) toast.success(r.reason)
      else toast(r.reason)
    })

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="m-pop max-h-[calc(100dvh-2rem)] gap-0 overflow-y-auto border border-[#2A2724] bg-[#161514] p-0 sm:max-w-[440px]">
        <div className="flex items-start gap-3.5 px-5 pt-5 sm:px-6 sm:pt-6">
          <span className="relative h-11 w-[66px] shrink-0">
            <span className="absolute left-0 rounded-full ring-[3px] ring-[#161514]">
              <Logo channel="telegram" size={44} />
            </span>
            <span className="absolute left-[22px] rounded-full ring-[3px] ring-[#161514]">
              <Logo channel="whatsapp" size={44} />
            </span>
          </span>
          <div className="min-w-0 flex-1 pt-0.5">
            <DialogTitle className="font-display text-[24px] leading-none font-normal text-text-light">Alerts in your chat</DialogTitle>
            <DialogDescription className="mt-2 text-[12.5px] text-text-dim">Only when something matters. Ask your analyst anytime.</DialogDescription>
          </div>
        </div>

        <div className="flex flex-col gap-3 px-5 py-5 sm:px-6">
          <Preview />
          {status === undefined ? (
            <div className="flex justify-center py-4">
              <Orbit className="text-gold-light" label="Loading" />
            </div>
          ) : status === null ? (
            <p className="text-[12.5px] text-[#8C8880]">Sidereon is offline right now.</p>
          ) : (
            (['telegram', 'whatsapp'] as const).map((c) => (
              <ChannelCard
                key={c}
                st={status[c]}
                pending={pending[c] ?? null}
                busy={busy}
                onLink={() => void link(c)}
                onTest={() => void test(c)}
                onOff={() => void off(c)}
              />
            ))
          )}
          <p className="text-[11.5px] text-[#6B6862]">Send /status for your plan, or STOP to turn alerts off from the chat.</p>
        </div>
      </DialogContent>
    </Dialog>
  )
}

export default ChatAlertsDialog
