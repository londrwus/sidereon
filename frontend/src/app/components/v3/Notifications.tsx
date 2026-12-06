// Notification rows (Pen v3 Protect "Notifications" + the Shell bell popover): 40 px thumb (event painting, else a gold
// object by kind), title, mono "WHEN · caption", gold unread dot, optional small button (n.action.label).
import { memo, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import type { AppNotification, NotificationKind } from '@/lib/types'
import { cn } from '@/lib/utils'
import { enterCls, iVar } from '../../motion'
import { useAutopilot } from '../../store/plan'
import { followNotification } from '../../store/ui'
import { MarketThumb } from '../v2/MarketThumb'

export interface NotificationListProps {
  items: AppNotification[]
  /** follow n.action: open_plan -> /app (plan row), open_step -> openHedge / rebalance, open_market -> /app/explore/:id */
  onAction: (n: AppNotification) => void
  /** max rows (bell popover: 5) */
  limit?: number
  className?: string
}

const OBJECT: Record<NotificationKind, string> = {
  prepared: '/assets/objects/coins.webp',
  checkup: '/assets/objects/astrolabe.webp',
  trigger: '/assets/objects/telescope.webp',
  info: '/assets/objects/compass.webp',
}

const hm = (d: Date) => `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`

/** "TODAY 08:00" · "YESTERDAY 14:12" · "MON 1 DEC" */
export function whenLabel(iso?: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const diff = Math.round((day(new Date()) - day(d)) / 86_400_000)
  if (diff === 0) return `TODAY ${hm(d)}`
  if (diff === 1) return `YESTERDAY ${hm(d)}`
  return d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }).replace(',', '').toUpperCase()
}

export function NotificationThumb({ n, size = 40 }: { n: Pick<AppNotification, 'image' | 'kind'>; size?: number }) {
  if (n.image) return <MarketThumb market={{ image: n.image, category: null }} size={size} rounded />
  return (
    <span className="grid shrink-0 place-items-center rounded-[8px] bg-[#1C1B19] ring-1 ring-white/8" style={{ width: size, height: size }}>
      <img src={OBJECT[n.kind] ?? OBJECT.info} alt="" width={size} height={size} loading="lazy" decoding="async" className="size-[88%] object-contain drop-shadow-[0_4px_8px_rgba(0,0,0,0.5)]" />
    </span>
  )
}

const Row = memo(function Row({ n, i, onAction }: { n: AppNotification; i: number; onAction: (n: AppNotification) => void }) {
  const when = whenLabel(n.created_at)
  return (
    <div className={cn('flex items-center gap-3 py-3', enterCls(i, 8))} style={iVar(i, { ['--m-delay' as string]: '80ms' })}>
      <NotificationThumb n={n} />
      <div className="min-w-0 flex-1">
        <div className="truncate text-[13.5px] text-text-light">{n.title}</div>
        <div className="mt-0.5 truncate font-mono text-[9.5px] tracking-[0.08em] text-[#8C8880] uppercase">
          {when}
          {when && n.caption ? ' · ' : ''}
          {n.caption}
        </div>
      </div>
      {!n.read && <span aria-label="New" className="size-1.5 shrink-0 rounded-full bg-[#E3C79A]" />}
      {n.action && (
        <button className="btn btn-sm btn-secondary-dark h-8 shrink-0 px-3 text-[12.5px]" onClick={() => onAction(n)}>
          {n.action.label}
        </button>
      )}
    </div>
  )
})

export function NotificationList({ items, onAction, limit, className }: NotificationListProps) {
  const shown = limit ? items.slice(0, limit) : items
  if (!shown.length)
    return (
      <div className={cn('flex items-center gap-3 py-4', className)}>
        <NotificationThumb n={{ kind: 'checkup', image: null }} />
        <div>
          <div className="text-[13.5px] text-text-light">All quiet</div>
          <div className="mt-0.5 font-mono text-[9.5px] tracking-[0.08em] text-[#8C8880]">AUTOPILOT IS WATCHING</div>
        </div>
      </div>
    )
  return (
    <div className={cn('divide-y divide-[#24221F]', className)}>
      {shown.map((n, i) => (
        <Row key={n.id} n={n} i={i} onAction={onAction} />
      ))}
    </div>
  )
}

/**
 * The default `onAction` for notification lists (Protect card, Shell bell): marks it read, then opens the step's
 * protection ticket / rebalance sheet, the plan on Today, or the market in Explore.
 */
export function useNotificationAction() {
  const navigate = useNavigate()
  const markRead = useAutopilot((s) => s.markRead)
  return useCallback(
    (n: AppNotification) => {
      if (!n.read) void markRead([n.id]).catch(() => undefined)
      followNotification(n, navigate)
    },
    [navigate, markRead],
  )
}

export default NotificationList
