// Autopilot sheet (Pen v3 / Autopilot Z2Bzt; route /app/protect/autopilot): telescope header + master toggle, a
// WHEN -> THEN rule builder (event painting, threshold slider with a NOW marker, two action tiles), the rule list and
// an activity feed. Rules only ever create notifications and prepared tickets, never trades.
import { useEffect, useMemo, useState, type ComponentType } from 'react'
import { BellRingingIcon, CalendarCheckIcon, ChartLineDownIcon, CheckCircleIcon, ShieldCheckIcon, ShieldWarningIcon, TrendUpIcon, XIcon, type IconProps } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { Popup, PopupContent, PopupDescription, PopupTitle } from '@/components/ui/popup'
import { Slider } from '@/components/ui/slider'
import { compactUsd, VENUE_LABEL } from '@/lib/format'
import type { AppNotification, AutopilotRuleInput, EventRisk, RuleAction, RuleTrigger } from '@/lib/types'
import { cn } from '@/lib/utils'
import { enterCls, iVar, Orbit } from '../../motion'
import { useAutopilot, usePlan } from '../../store/plan'
import { downside, shortQuestion, useRisk } from '../../store/risk'
import { SegIndicator, useSegGroup } from '../RiskKit'
import { MarketThumb } from '../v2/MarketThumb'
import { whenLabel } from './Notifications'
import { GoldToggle, RuleRow } from './RuleRow'

export interface AutopilotSheetProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** preselect this event in the builder (e.g. "Let Autopilot watch it") */
  marketId?: string | null
}

type Template = 'above' | 'below' | 'move' | 'bad' | 'weekly'

const TEMPLATES: {
  key: Template
  label: string
  Icon: ComponentType<IconProps>
}[] = [
  { key: 'above', label: 'Odds up', Icon: TrendUpIcon },
  { key: 'below', label: 'Odds down', Icon: ChartLineDownIcon },
  { key: 'move', label: 'Big move', Icon: BellRingingIcon },
  { key: 'bad', label: 'Bad case', Icon: ShieldWarningIcon },
  { key: 'weekly', label: 'Check-up', Icon: CalendarCheckIcon },
]

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const HOURS = [8, 12, 18]
const hh = (h: number) => `${String(h).padStart(2, '0')}:00`
const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v))
const round5 = (p: number) => Math.round(p * 20) / 20

/** Radix keeps a 20 px thumb inside the track: a marker at the same value sits where the thumb would. */
const thumbLeft = (pct: number) => `calc(${pct}% + ${10 - pct * 0.2}px)`

function ThenTile({ on, disabled, onClick, Icon, label }: { on: boolean; disabled?: boolean; onClick: () => void; Icon: ComponentType<IconProps>; label: string }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        'm-press flex flex-col items-center justify-center gap-2.5 rounded-[12px] border px-3 py-5 text-[13.5px] transition-colors duration-[240ms] disabled:cursor-not-allowed disabled:opacity-35',
        on ? 'border-[#C69A5B] bg-[#241C13] text-text-light' : 'border-[#2A2724] bg-[#161514] text-[#A9A49B] hover:border-[#3A3229]',
      )}
    >
      <Icon className={cn('size-5', on ? 'text-gold-light' : 'text-[#8C8880]')} />
      {label}
    </button>
  )
}

const ACT_ICON: Record<AppNotification['kind'], ComponentType<IconProps>> = {
  prepared: ShieldCheckIcon,
  checkup: CalendarCheckIcon,
  trigger: BellRingingIcon,
  info: CheckCircleIcon,
}

function sameTrigger(a: RuleTrigger, b: RuleTrigger): boolean {
  if (a.type !== b.type) return false
  if ((a.type === 'odds_above' || a.type === 'odds_below') && (b.type === 'odds_above' || b.type === 'odds_below')) return a.market_id === b.market_id && Math.abs(a.threshold - b.threshold) < 0.001
  if (a.type === 'odds_move' && b.type === 'odds_move') return a.market_id === b.market_id && a.points === b.points
  if (a.type === 'bad_case_below' && b.type === 'bad_case_below') return Math.abs(a.usd - b.usd) < 1
  if (a.type === 'schedule' && b.type === 'schedule') return a.weekday === b.weekday && a.hour === b.hour
  return false
}

export function AutopilotSheet({ open, onOpenChange, marketId }: AutopilotSheetProps) {
  const rules = useAutopilot((s) => s.rules)
  const notifications = useAutopilot((s) => s.notifications)
  const lastRun = useAutopilot((s) => s.lastRun)
  const load = useAutopilot((s) => s.load)
  const create = useAutopilot((s) => s.create)
  const update = useAutopilot((s) => s.update)
  const remove = useAutopilot((s) => s.remove)
  const events = useRisk((s) => s.events)
  const eventsStatus = useRisk((s) => s.eventsStatus)
  const loadEvents = useRisk((s) => s.loadEvents)
  const badNow = usePlan((s) => s.plan?.baseline.bad_case_usd ?? null)

  const top = useMemo(
    () =>
      [...events]
        .filter((e) => downside(e) > 1)
        .sort((a, b) => downside(b) - downside(a))
        .slice(0, 6),
    [events],
  )
  const [template, setTemplate] = useState<Template>('above')
  const [eventId, setEventId] = useState<string | null>(null)
  const [threshold, setThreshold] = useState<number | null>(null)
  const [points, setPoints] = useState(10)
  const [badMult, setBadMult] = useState(1.25)
  const [weekday, setWeekday] = useState(1)
  const [hour, setHour] = useState(8)
  const [prepare, setPrepare] = useState(true)
  const [notify, setNotify] = useState(true)
  const [saving, setSaving] = useState(false)
  const seg = useSegGroup()

  useEffect(() => {
    if (!open) return
    void load()
    if (eventsStatus === 'idle') void loadEvents()
  }, [open, load, eventsStatus, loadEvents])

  useEffect(() => {
    if (open && marketId) {
      setTemplate('above')
      setEventId(marketId)
      setThreshold(null)
    }
  }, [open, marketId])

  // default to the biggest risk nobody watches yet, so "Save rule" never repeats a starter rule
  const watched = useMemo(() => new Set(rules.flatMap((r) => ('market_id' in r.trigger ? [r.trigger.market_id] : []))), [rules])
  const ev: EventRisk | undefined = events.find((e) => e.market.id === eventId) ?? top.find((e) => !watched.has(e.market.id)) ?? top[0]
  const now = ev?.market.prob_yes ?? 0.3
  const odds = template === 'above' || template === 'below' || template === 'move'
  const th = threshold ?? clamp(round5(template === 'below' ? now - 0.1 : Math.max(now + 0.1, 0.4)), 0.05, 0.95)
  const badLine = badNow != null ? Math.round((badNow * badMult) / 500) * 500 : null
  const canPrepare = odds && template !== 'move'

  const enabledAny = rules.some((r) => r.enabled)
  const setAll = (v: boolean) => {
    for (const r of rules) if (r.enabled !== v) void update(r.id, { enabled: v }).catch(() => toast.error('Could not update the rule.'))
  }

  const save = async () => {
    let trigger: RuleTrigger
    // no market_title: the server (and the mock) word-cut the label the same way as the starter rules
    if (template === 'above' || template === 'below') {
      if (!ev) return
      trigger = {
        type: template === 'above' ? 'odds_above' : 'odds_below',
        market_id: ev.market.id,
        threshold: th,
      }
    } else if (template === 'move') {
      if (!ev) return
      trigger = {
        type: 'odds_move',
        market_id: ev.market.id,
        points,
        window_hours: 24,
      }
    } else if (template === 'bad') {
      if (badLine == null) return
      trigger = { type: 'bad_case_below', usd: badLine, horizon_days: 90 }
    } else trigger = { type: 'schedule', every: 'week', weekday, hour }
    const actions: RuleAction[] = [...(canPrepare && prepare ? (['prepare_protection'] as const) : []), ...(notify || !(canPrepare && prepare) ? (['notify'] as const) : [])]
    const input: AutopilotRuleInput = { trigger, actions, enabled: true }
    const same = rules.find((r) => sameTrigger(r.trigger, trigger))
    if (same) {
      toast.message('Already watching', { description: same.label })
      return
    }
    setSaving(true)
    try {
      const r = await create(input)
      toast.success('Rule saved', { description: r.label })
      setThreshold(null)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not save the rule.')
    } finally {
      setSaving(false)
    }
  }

  const checked = lastRun ? new Date(lastRun) : null
  const nextCheck = checked ? new Date(lastRun + 10 * 60_000) : null
  const hm = (d: Date) => `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`

  return (
    <Popup open={open} onOpenChange={onOpenChange}>
      <PopupContent className="sm:max-w-[560px]">
        <div
          className="relative shrink-0 overflow-hidden border-b border-[#24221F] px-6 pt-7 pb-6 sm:px-7"
          style={{
            background: 'radial-gradient(60% 130% at 85% 10%, rgba(122,82,48,0.32), rgba(122,82,48,0) 100%)',
          }}
        >
          <img
            src="/assets/objects/telescope.webp"
            alt=""
            aria-hidden
            width={190}
            height={190}
            decoding="async"
            className="pointer-events-none absolute -top-3 right-8 h-[104px] w-auto object-contain opacity-40 drop-shadow-[0_18px_30px_rgba(0,0,0,0.6)] sm:h-[178px] sm:opacity-100"
          />
          <button
            onClick={() => onOpenChange(false)}
            className="absolute top-3 right-3 z-10 grid size-8 place-items-center rounded-[8px] bg-[#121110]/60 text-text-dim transition-colors hover:bg-white/5 hover:text-text-light"
            aria-label="Close"
          >
            <XIcon className="size-4" />
          </button>
          <div className="relative flex items-center gap-3">
            <PopupTitle className="font-display text-[34px] leading-none font-normal text-text-light">Autopilot</PopupTitle>
            {rules.length > 0 && (
              <span className="mt-1 flex items-center gap-2">
                <GoldToggle checked={enabledAny} onChange={setAll} label={`Autopilot: ${enabledAny ? 'watching' : 'paused'}`} />
                <span className={cn('font-mono text-[10px] tracking-[0.1em]', enabledAny ? 'text-gold-light' : 'text-[#8C8880]')}>{enabledAny ? 'WATCHING' : 'PAUSED'}</span>
              </span>
            )}
          </div>
          <PopupDescription className="relative mt-2.5 text-[14px] text-[#A9A49B]">Prepares protection. You sign.</PopupDescription>
          <div className="relative mt-2 font-mono text-[10px] tracking-[0.1em] text-[#8C8880]">
            {rules.length} RULE{rules.length === 1 ? '' : 'S'}
            {checked && nextCheck ? ` · CHECKED ${hm(checked)} · NEXT ${hm(nextCheck)}` : ''}
          </div>
        </div>

        <section className="shrink-0 space-y-4 border-b border-[#24221F] px-6 py-5 sm:px-7">
          <div className="font-mono text-[10px] tracking-[0.1em] text-gold">NEW RULE</div>
          <div role="radiogroup" aria-label="Rule type" className="isolate flex flex-wrap gap-1 rounded-[10px] border border-[#2A2724] bg-[#121110] p-1">
            {TEMPLATES.map(({ key, label, Icon }) => (
              <button
                key={key}
                role="radio"
                aria-checked={template === key}
                onClick={() => {
                  setTemplate(key)
                  setThreshold(null)
                }}
                className={cn(
                  'relative flex h-8 flex-1 items-center justify-center gap-1.5 rounded-[7px] px-2 text-[12px] whitespace-nowrap transition-colors',
                  template === key ? 'text-text-light' : 'text-[#8C8880] hover:text-text-light',
                )}
              >
                {template === key && <SegIndicator group={seg} />}
                <Icon className="size-3.5" />
                {label}
              </button>
            ))}
          </div>

          <div className="rounded-[12px] border border-[#2A2724] bg-[#161514] px-4 py-4 sm:px-5">
            <div className="flex items-center gap-3">
              <span className="hidden w-12 shrink-0 font-mono text-[10px] tracking-[0.1em] text-[#8C8880] sm:inline">WHEN</span>
              {odds ? (
                ev ? (
                  <>
                    <MarketThumb market={ev.market} size={40} rounded />
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[14.5px] text-text-light">{shortQuestion(ev.market.question, 34)}</div>
                      <div className="mt-0.5 truncate font-mono text-[10px] tracking-[0.08em] text-[#8C8880] uppercase">
                        {VENUE_LABEL[ev.market.venue] ?? ev.market.venue} · NOW {Math.round(now * 100)}%
                      </div>
                    </div>
                  </>
                ) : (
                  <div className="flex-1 text-[13px] text-[#8C8880]">{eventsStatus === 'loading' ? <Orbit label="Loading events" /> : 'No events to watch yet'}</div>
                )
              ) : template === 'bad' ? (
                <>
                  <img src="/assets/objects/compass.webp" alt="" width={40} height={40} className="size-10 shrink-0 object-contain" />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[14.5px] text-text-light">Bad case gets worse</div>
                    <div className="mt-0.5 font-mono text-[10px] tracking-[0.08em] text-[#8C8880]">NOW {badNow != null ? compactUsd(badNow).toUpperCase() : '—'} · 90 DAYS</div>
                  </div>
                </>
              ) : (
                <>
                  <img src="/assets/objects/astrolabe.webp" alt="" width={40} height={40} className="size-10 shrink-0 object-contain" />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[14.5px] text-text-light">Weekly check-up</div>
                    <div className="mt-0.5 font-mono text-[10px] tracking-[0.08em] text-[#8C8880]">PLAN + BAD CASE + EVENTS</div>
                  </div>
                </>
              )}
              <div className="shrink-0 font-display text-[30px] leading-none text-gold-light tabular">
                {template === 'above'
                  ? `> ${Math.round(th * 100)}%`
                  : template === 'below'
                    ? `< ${Math.round(th * 100)}%`
                    : template === 'move'
                      ? `± ${points} pts`
                      : template === 'bad'
                        ? badLine != null
                          ? compactUsd(badLine)
                          : '—'
                        : `${DAYS[weekday]} ${hh(hour)}`}
              </div>
            </div>

            {odds && top.length > 1 && (
              <div className="mt-4 flex gap-1.5 overflow-x-auto pb-1 [scrollbar-width:none]">
                {top.map((e) => (
                  <button
                    key={e.market.id}
                    onClick={() => {
                      setEventId(e.market.id)
                      setThreshold(null)
                    }}
                    className={cn(
                      'flex shrink-0 items-center gap-2 rounded-[8px] border py-1 pr-2.5 pl-1 text-[12px] transition-colors',
                      ev?.market.id === e.market.id ? 'border-[#C69A5B] bg-[#241C13] text-text-light' : 'border-[#2A2724] text-[#A9A49B] hover:border-[#3A3229]',
                    )}
                  >
                    <MarketThumb market={e.market} size={22} rounded />
                    {shortQuestion(e.market.question, 20)}
                  </button>
                ))}
              </div>
            )}

            <div className="mt-5 px-1">
              {template === 'above' || template === 'below' ? (
                <div className="relative pb-6">
                  <Slider className="gold-slider" min={5} max={95} step={5} value={[Math.round(th * 100)]} onValueChange={(v) => setThreshold(v[0] / 100)} aria-label="Odds line" />
                  <div
                    className="pointer-events-none absolute top-0 h-6 -translate-x-1/2"
                    style={{
                      left: thumbLeft(((clamp(now, 0.05, 0.95) - 0.05) / 0.9) * 100),
                    }}
                  >
                    <div className="mx-auto -mt-[3px] h-3.5 w-[2px] rounded-full bg-[#F4F2EE]" />
                    <div className="mt-1 font-mono text-[9.5px] tracking-[0.08em] whitespace-nowrap text-[#A9A49B]">NOW {Math.round(now * 100)}%</div>
                  </div>
                </div>
              ) : template === 'move' ? (
                <div className="pb-2">
                  <Slider className="gold-slider" min={5} max={30} step={5} value={[points]} onValueChange={(v) => setPoints(v[0])} aria-label="Points" />
                  <div className="mt-2 flex justify-between font-mono text-[9.5px] text-[#6B6862]">
                    <span>5 PTS</span>
                    <span>IN 24 HOURS</span>
                    <span>30 PTS</span>
                  </div>
                </div>
              ) : template === 'bad' ? (
                <div className="relative pb-6">
                  <Slider
                    className="gold-slider"
                    min={100}
                    max={200}
                    step={5}
                    value={[Math.round(badMult * 100)]}
                    onValueChange={(v) => setBadMult(v[0] / 100)}
                    aria-label="Bad case line"
                    disabled={badNow == null}
                  />
                  <div className="pointer-events-none absolute top-0 h-6 -translate-x-1/2" style={{ left: thumbLeft(0) }}>
                    <div className="mx-auto -mt-[3px] h-3.5 w-[2px] rounded-full bg-[#F4F2EE]" />
                    <div className="mt-1 font-mono text-[9.5px] tracking-[0.08em] whitespace-nowrap text-[#A9A49B]">NOW</div>
                  </div>
                </div>
              ) : (
                <div className="flex flex-wrap items-center gap-1.5">
                  {DAYS.map((d, i) => (
                    <button
                      key={d}
                      onClick={() => setWeekday(i)}
                      className={cn('h-8 rounded-[7px] border px-2.5 font-mono text-[11px]', weekday === i ? 'border-[#C69A5B] bg-[#241C13] text-text-light' : 'border-[#2A2724] text-[#8C8880]')}
                    >
                      {d.toUpperCase()}
                    </button>
                  ))}
                  <span className="mx-1 h-5 w-px bg-[#2A2724]" />
                  {HOURS.map((h) => (
                    <button
                      key={h}
                      onClick={() => setHour(h)}
                      className={cn('h-8 rounded-[7px] border px-2.5 font-mono text-[11px]', hour === h ? 'border-[#C69A5B] bg-[#241C13] text-text-light' : 'border-[#2A2724] text-[#8C8880]')}
                    >
                      {hh(h)}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="font-mono text-[10px] tracking-[0.1em] text-[#8C8880]">THEN</div>
          <div className="grid grid-cols-2 gap-3">
            <ThenTile on={canPrepare && prepare} disabled={!canPrepare} onClick={() => setPrepare((v) => !v)} Icon={ShieldCheckIcon} label="Prepare protection" />
            <ThenTile on={notify || !(canPrepare && prepare)} onClick={() => setNotify((v) => !v)} Icon={BellRingingIcon} label="Notify me" />
          </div>
          <div className="flex flex-wrap items-center gap-3 pt-1">
            <button className="btn btn-md btn-primary" disabled={saving || (odds && !ev) || (template === 'bad' && badLine == null)} onClick={() => void save()}>
              {saving && <Orbit className="text-current" label="Saving" />}
              Save rule
            </button>
            <span className="text-[13px] text-[#8C8880]">Nothing trades until you sign</span>
          </div>
        </section>

        <section className="shrink-0 border-b border-[#24221F] px-6 py-5 sm:px-7">
          <div className="font-mono text-[10px] tracking-[0.1em] text-[#8C8880]">YOUR RULES</div>
          {rules.length ? (
            <div className="mt-1 divide-y divide-[#24221F]">
              {rules.map((r, i) => (
                <div key={r.id} className={enterCls(i)} style={iVar(i)}>
                  <RuleRow
                    rule={r}
                    onToggle={(id, enabled) => void update(id, { enabled }).catch(() => toast.error('Could not update the rule.'))}
                    onRemove={(rule) =>
                      void remove(rule.id).then(
                        () =>
                          toast.success('Rule removed', {
                            description: rule.label,
                          }),
                        () => toast.error('Could not remove the rule.'),
                      )
                    }
                  />
                </div>
              ))}
            </div>
          ) : (
            <div className="py-4 text-[13px] text-[#8C8880]">No rules yet</div>
          )}
        </section>

        <section className="shrink-0 px-6 py-5 sm:px-7">
          <div className="font-mono text-[10px] tracking-[0.1em] text-[#8C8880]">ACTIVITY</div>
          <div className="mt-2 space-y-1">
            {checked && (
              <div className="flex items-center gap-3 py-2">
                <span className="grid size-7 shrink-0 place-items-center rounded-full border border-[#2E2B27] bg-[#1C1B19] text-[#A9A49B]">
                  <CheckCircleIcon className="size-3.5" />
                </span>
                <span className="flex-1 truncate text-[13.5px] text-[#D8D4CC]">Checked {rules.filter((r) => r.enabled).length} rules</span>
                <span className="font-mono text-[10px] tracking-[0.08em] text-[#6B6862]">{whenLabel(checked.toISOString())}</span>
              </div>
            )}
            {notifications.slice(0, 5).map((n) => {
              const Icon = ACT_ICON[n.kind] ?? CheckCircleIcon
              return (
                <div key={n.id} className="flex items-center gap-3 py-2">
                  <span className="grid size-7 shrink-0 place-items-center rounded-full border border-[#2E2B27] bg-[#1C1B19] text-[#A9A49B]">
                    <Icon className="size-3.5" />
                  </span>
                  <span className="flex-1 truncate text-[13.5px] text-[#D8D4CC]">{n.title}</span>
                  <span className="font-mono text-[10px] tracking-[0.08em] text-[#6B6862]">{whenLabel(n.created_at)}</span>
                </div>
              )
            })}
          </div>
        </section>
      </PopupContent>
    </Popup>
  )
}

export default AutopilotSheet
