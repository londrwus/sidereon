// Platform v4 Bell Popover (Pen N5AHvb): the only place for notifications. Tabs "Alerts" (with the unread count) and
// "Autopilot log" (what each rule last did), 64 px rows with painting thumbs, footer: Edit rules / Chat alerts /
// Solflare alerts. Data is the Autopilot store's, loaded once after the first screen's data (revisits make no request).
import { useEffect, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { BellIcon, BellRingingIcon, CheckIcon, ShieldCheckIcon, SlidersHorizontalIcon, TelegramLogoIcon } from '@phosphor-icons/react'
import type { AppNotification, AutopilotRule } from '@/lib/types'
import { whenApiQuiet } from '@/lib/api'
import { cn } from '@/lib/utils'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { followNotification } from '../../store/ui'
import { unreadCount, useAutopilot } from '../../store/plan'
import { enterCls, iVar } from '../../motion'
import { NotificationThumb } from '../v3/Notifications'
import { MarketThumb } from '../v2/MarketThumb'
import { useChatAlerts } from '../ChatAlerts'
import { useSolflareAlerts } from '../SolflareAlerts'
import { agoShort } from './nav'

type Tab = 'alerts' | 'log'

export const headerIconBtn =
  'm-press m-tint relative grid size-9 shrink-0 place-items-center rounded-lg border border-[#2A2724] bg-[#161514] text-[#D6D1C9] hover:text-text-light'

function Row({ i, thumb, title, meta, time, unread, onClick }: { i: number; thumb: ReactNode; title: string; meta: string; time: string; unread?: boolean; onClick?: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        'flex w-full items-center gap-3 px-4 py-3 text-left transition-colors duration-200 hover:bg-white/[0.03]',
        unread && 'bg-[#C69A5B]/[0.05]',
        enterCls(i, 6),
      )}
      style={iVar(i, { ['--m-delay' as string]: '40ms' })}
    >
      {thumb}
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13px] font-medium text-[#F4F2EE]">{title}</span>
        {meta && <span className="mt-1 block truncate font-mono text-[10px] tracking-[0.05em] text-[#8C8880] uppercase">{meta}</span>}
      </span>
      {time && <span className="shrink-0 font-mono text-[10px] text-[#6B6862]">{time}</span>}
    </button>
  )
}

function RuleThumb({ rule }: { rule: AutopilotRule }) {
  if (rule.image) return <MarketThumb market={{ image: rule.image, category: null }} size={40} rounded />
  return (
    <span className={cn('grid size-10 shrink-0 place-items-center rounded-[8px]', rule.enabled ? 'bg-[#8FBF8A]/[0.12] text-[#8FBF8A]' : 'bg-white/[0.04] text-[#6B6862]')}>
      <ShieldCheckIcon className="size-[18px]" />
    </span>
  )
}

function Empty({ text }: { text: string }) {
  return (
    <div className="m-fade-in flex flex-col items-center gap-2 px-4 py-8 text-center">
      <CheckIcon className="size-5 text-up" />
      <span className="text-[12.5px] text-text-dim">{text}</span>
    </div>
  )
}

function FooterAction({ icon: Icon, label, onClick }: { icon: typeof BellIcon; label: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="m-press inline-flex items-center gap-1.5 text-[12px] whitespace-nowrap text-[#C9C3B9] transition-colors hover:text-text-light">
      <Icon className="size-3.5 text-[#C69A5B]" />
      {label}
    </button>
  )
}

export function BellPopover() {
  const items = useAutopilot((s) => s.notifications)
  const rules = useAutopilot((s) => s.rules)
  const status = useAutopilot((s) => s.status)
  const load = useAutopilot((s) => s.load)
  const markRead = useAutopilot((s) => s.markRead)
  const openChat = useChatAlerts((s) => s.setOpen)
  const openSolflare = useSolflareAlerts((s) => s.setOpen)
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [tab, setTab] = useState<Tab>('alerts')
  const unread = unreadCount(items)

  useEffect(() => {
    let alive = true
    void whenApiQuiet(400, 8000).then(() => {
      if (alive) void load()
    })
    return () => {
      alive = false
    }
  }, [load])

  const onOpenChange = (next: boolean) => {
    setOpen(next)
    if (next) setTab('alerts')
    // opening shows the new rows tinted; closing marks them read
    if (!next && unread) void markRead().catch(() => undefined)
  }
  const close = () => onOpenChange(false)
  const follow = (n: AppNotification) => {
    close()
    followNotification(n, navigate)
  }
  const loading = status === 'loading' || status === 'idle'
  const log = [...rules].sort((a, b) => Number(b.enabled) - Number(a.enabled) || (b.last_fired_at ?? b.last_checked_at ?? '').localeCompare(a.last_fired_at ?? a.last_checked_at ?? ''))

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger asChild>
        <button aria-label={unread ? `Notifications, ${unread} new` : 'Notifications'} className={headerIconBtn}>
          <BellIcon className="size-[17px]" />
          {unread > 0 && <span className="m-fade-in absolute top-2 right-[7px] size-[7px] rounded-full bg-[#D9775C] ring-[1.5px] ring-[#161514]" />}
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="end"
        sideOffset={12}
        collisionPadding={8}
        className="w-[min(380px,calc(100vw-16px))] gap-0 overflow-hidden rounded-[14px] border border-[#2E2B27] bg-[#1A1917] p-0 shadow-[0_24px_48px_-12px_rgba(0,0,0,0.6)] ring-0"
      >
        <div role="tablist" className="flex h-12 items-stretch gap-5 border-b border-[#2A2724] px-4">
          {(
            [
              ['alerts', 'Alerts'],
              ['log', 'Autopilot log'],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              role="tab"
              aria-selected={tab === key}
              onClick={() => setTab(key)}
              className={cn(
                'relative flex items-center gap-1.5 text-[13px] font-medium transition-colors',
                tab === key ? 'text-[#F4F2EE]' : 'text-[#8C8880] hover:text-[#C9C3B9]',
              )}
            >
              {label}
              {key === 'alerts' && unread > 0 && (
                <span className="grid h-[18px] min-w-[18px] place-items-center rounded-full bg-[#D9775C] px-1.5 font-mono text-[10px] leading-none text-[#1A0E0A]">{unread}</span>
              )}
              <span
                aria-hidden
                className={cn('absolute inset-x-0 bottom-0 h-0.5 origin-left rounded-[1px] bg-[#C69A5B] transition-[scale,opacity] duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)]', tab === key ? 'scale-x-100 opacity-100' : 'scale-x-0 opacity-0')}
              />
            </button>
          ))}
        </div>

        <div className="max-h-[min(392px,60dvh)] overflow-y-auto py-1.5">
          {tab === 'alerts' ? (
            items.length ? (
              items.slice(0, 8).map((n, i) => (
                <Row key={n.id} i={i} thumb={<NotificationThumb n={n} />} title={n.title} meta={n.caption} time={agoShort(n.created_at)} unread={!n.read} onClick={() => follow(n)} />
              ))
            ) : (
              <Empty text={loading ? 'Checking…' : 'Nothing new. Autopilot is watching.'} />
            )
          ) : log.length ? (
            log.map((r, i) => (
              <Row
                key={r.id}
                i={i}
                thumb={<RuleThumb rule={r} />}
                title={r.label}
                meta={[r.enabled ? r.action_label : 'PAUSED', r.status].filter(Boolean).join(' · ')}
                time={agoShort(r.last_fired_at ?? r.last_checked_at)}
                onClick={() => {
                  close()
                  navigate('/app/protect/autopilot')
                }}
              />
            ))
          ) : (
            <Empty text={loading ? 'Checking…' : 'No rules yet. Add one in Protect.'} />
          )}
        </div>

        <div className="flex items-center gap-4 overflow-x-auto border-t border-[#2A2724] bg-[#161514] px-4 py-3">
          <FooterAction
            icon={SlidersHorizontalIcon}
            label="Edit rules"
            onClick={() => {
              close()
              navigate('/app/protect/autopilot')
            }}
          />
          <FooterAction
            icon={TelegramLogoIcon}
            label="Chat alerts"
            onClick={() => {
              close()
              openChat(true)
            }}
          />
          <FooterAction
            icon={BellRingingIcon}
            label="Solflare alerts"
            onClick={() => {
              close()
              openSolflare(true)
            }}
          />
        </div>
      </PopoverContent>
    </Popover>
  )
}
