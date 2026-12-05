import { cn } from '@/lib/utils'
import { MARK, VENUE_NAME, type Venue } from '../data'

/** Round brand mark (ticker or venue logo) from /assets/marks. */
export function Mark({ name, size = 16, className, label, eager = false }: { name: string; size?: number; className?: string; label?: string; eager?: boolean }) {
  return (
    <img
      src={MARK(name)}
      alt={label ?? ''}
      aria-hidden={label ? undefined : true}
      width={size}
      height={size}
      loading={eager ? undefined : 'lazy'}
      decoding="async"
      draggable={false}
      className={cn('shrink-0 rounded-full bg-white/5 object-cover', className)}
      style={{ width: size, height: size }}
    />
  )
}

export function VenueMark({ venue, size = 16, className }: { venue: Venue; size?: number; className?: string }) {
  return <Mark name={venue} size={size} label={VENUE_NAME[venue]} className={className} />
}
