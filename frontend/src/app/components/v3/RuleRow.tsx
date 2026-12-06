// One Autopilot rule (Pen v3 / Rule Row Rd7di): icon box, label + mono action caption, live status chip, gold toggle.
import { memo, type ComponentType } from 'react'
import { BellRingingIcon, CalendarCheckIcon, ShieldWarningIcon, TrendDownIcon, XIcon, type IconProps } from '@phosphor-icons/react'
import type { AutopilotRule } from '@/lib/types'
import { cn } from '@/lib/utils'

export interface RuleRowProps {
  rule: AutopilotRule
  onToggle: (id: string, enabled: boolean) => void
  onOpen?: (rule: AutopilotRule) => void
  /** shows a small remove button (Autopilot sheet) */
  onRemove?: (rule: AutopilotRule) => void
  className?: string
}

const ICONS: Record<string, ComponentType<IconProps>> = {
  'bell-ringing': BellRingingIcon,
  'trend-down': TrendDownIcon,
  'calendar-check': CalendarCheckIcon,
  'shield-warning': ShieldWarningIcon,
}

export function RuleIcon({ name, className }: { name?: string | null; className?: string }) {
  const Icon = ICONS[name ?? ''] ?? BellRingingIcon
  return (
    <span className={cn('grid size-9 shrink-0 place-items-center rounded-[8px] border border-[#2E2B27] bg-[#1C1B19] text-[#D8D4CC]', className)}>
      <Icon className="size-[17px]" />
    </span>
  )
}

/** Gold switch (Pen: 36 x 20 bronze track, light knob). The knob moves with transform only. */
export function GoldToggle({ checked, onChange, label, className }: { checked: boolean; onChange: (v: boolean) => void; label: string; className?: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={(e) => {
        e.stopPropagation()
        onChange(!checked)
      }}
      className={cn(
        'relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors duration-[240ms] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#C69A5B]',
        checked ? 'border-[#A8763F] bg-[#C69A5B]' : 'border-[#34312E] bg-[#2A2826]',
        className,
      )}
    >
      <span
        className={cn(
          'absolute left-[2px] size-[14px] rounded-full bg-[#F4F2EE] shadow-[0_1px_2px_rgba(0,0,0,0.4)] transition-transform duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)]',
          checked ? 'translate-x-4' : 'translate-x-0 bg-[#8C8880]',
        )}
      />
    </button>
  )
}

export const RuleRow = memo(function RuleRow({ rule, onToggle, onOpen, onRemove, className }: RuleRowProps) {
  // made by Sidereon from a Watch event's level (v3:intel)
  const auto = rule.source === 'auto'
  return (
    <div
      onClick={onOpen ? () => onOpen(rule) : undefined}
      className={cn('group flex items-center gap-3 py-3', onOpen && 'cursor-pointer', !rule.enabled && 'opacity-60', 'transition-opacity duration-[240ms]', className)}
    >
      <RuleIcon name={rule.icon} />
      <div className="min-w-0 flex-1">
        <div className="flex min-w-0 items-center gap-2">
          <span className="truncate text-[14px] text-text-light">{rule.label}</span>
          {auto && (
            <span className="shrink-0 rounded-[4px] bg-[#E3C79A]/12 px-1.5 py-[3px] font-mono text-[9px] leading-none tracking-[0.1em] text-[#E3C79A] uppercase">Auto</span>
          )}
        </div>
        <div className="mt-0.5 truncate font-mono text-[10px] tracking-[0.08em] text-[#8C8880] uppercase" title={auto ? rule.action_label : undefined}>
          {auto ? 'Sidereon watches this for you' : rule.action_label}
        </div>
      </div>
      {rule.status && (
        <span className="hidden shrink-0 rounded-[5px] bg-[#232120] px-2 py-1 font-mono text-[10px] tracking-[0.06em] text-[#A9A49B] uppercase min-[440px]:inline">{rule.status}</span>
      )}
      <GoldToggle checked={rule.enabled} onChange={(v) => onToggle(rule.id, v)} label={`${rule.label}: ${rule.enabled ? 'on' : 'off'}`} />
      {onRemove && (
        <button
          type="button"
          aria-label={`Remove ${rule.label}`}
          onClick={(e) => {
            e.stopPropagation()
            onRemove(rule)
          }}
          className="grid size-7 shrink-0 place-items-center rounded-[6px] text-[#6B6862] transition-colors hover:bg-white/5 hover:text-text-light"
        >
          <XIcon className="size-3.5" />
        </button>
      )}
    </div>
  )
})

export default RuleRow
