// "Your bets" and "Idle money" for the Portfolio tab: the same parts Today's For-you card shows (one implementation,
// in components/ForYou.tsx), here without the profile header and the upside ideas. Reads the cached For-you lens.
import type { ForYou } from '@/lib/types'
import { cn } from '@/lib/utils'
import { ForYouCard } from '../ForYou'
import { useForYouData } from '../../store/foryou'

/** The lens reduced to the prediction book and idle money (no cases, no upside), in that order. */
function bookAndIdle(d: ForYou): ForYou {
  return {
    ...d,
    upside: [],
    good_case_usd: null,
    bad_case_usd: null,
    profile: { ...d.profile, focus: ['book', 'idle'] },
  }
}

export function BetsAndIdle({ className }: { className?: string }) {
  const { data, status } = useForYouData()
  const has = !!data && (!!data.book?.positions.length || data.idle.length > 0)
  if (!has) return null
  return (
    <ForYouCard
      data={bookAndIdle(data!)}
      loading={status === 'loading'}
      // the card's own header ("For you", style chip, profile line) is Today's; here the parts stand alone
      className={cn('[&>div:first-child]:hidden [&>div:nth-child(2)]:border-t-0 [&>div:nth-child(2)]:pt-0', className)}
    />
  )
}

export default BetsAndIdle
