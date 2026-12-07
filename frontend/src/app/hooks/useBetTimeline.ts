// The held prediction bets as coming-up events: each one is decided on its market's end date, and the outcome that
// goes against the bet costs its whole stake. /risk/events only lists markets that move the other holdings, so a
// predictions-only book would otherwise show "Nothing on the horizon" while every position resolves soon.
import { useEffect, useMemo, useState } from 'react'
import { api } from '@/lib/api'
import { daysUntil } from '@/lib/format'
import type { Holding, Market, TimelineEvent } from '@/lib/types'
import { categoryArt } from '../components/v2/MarketThumb'
import { shortQuestion } from '../derive'
import { usePortfolio } from '../store/portfolio'

const seen = new Map<string, Market | null>()

const holdsYes = (h: Holding, m: Market) => {
  const s = h.symbol.trim().toLowerCase()
  return s === 'yes' || (s !== 'no' && (m.outcomes?.[0]?.name ?? '').toLowerCase() === s)
}

export function useBetTimeline(): TimelineEvent[] {
  const holdings = usePortfolio((s) => s.portfolio?.holdings)
  const bets = useMemo(() => (holdings ?? []).filter((h) => h.asset_class === 'prediction' && h.market_id && h.value_usd > 0), [holdings])
  const ids = useMemo(() => [...new Set(bets.map((b) => b.market_id!))].sort().join('|'), [bets])
  const [markets, setMarkets] = useState<Record<string, Market | null>>({})

  useEffect(() => {
    if (!ids) return
    let live = true
    const want = ids.split('|')
    void Promise.all(
      want.map(async (id) => {
        if (!seen.has(id)) seen.set(id, await api.market(id).catch(() => null))
        return [id, seen.get(id) ?? null] as const
      }),
    ).then((rows) => live && setMarkets(Object.fromEntries(rows)))
    return () => {
      live = false
    }
  }, [ids])

  return useMemo(() => {
    const byMarket = new Map<string, TimelineEvent>()
    for (const h of bets) {
      const m = markets[h.market_id!]
      if (!m) continue
      const yes = holdsYes(h, m)
      const prev = byMarket.get(m.id)
      byMarket.set(m.id, {
        market_id: m.id,
        title: shortQuestion(m.event_title ?? m.question, 28),
        venue: m.venue,
        image: m.image ?? categoryArt(m.category, 'md'),
        category: m.category ?? null,
        date: m.end_date ?? null,
        days_away: daysUntil(m.end_date),
        prob: m.prob_yes,
        change_24h: m.change_24h ?? null,
        impact_usd: (prev?.impact_usd ?? 0) - h.value_usd,
        side: yes ? 'no' : 'yes',
        symbols: [h.symbol],
        severity: 'moderate',
        materiality: null,
        bet: yes ? 'yes' : 'no',
      })
    }
    return [...byMarket.values()]
  }, [bets, markets])
}

/** Risk events and held bets on one date-ordered list; a bet's market that is also a risk event keeps the risk row. */
export function withBets(events: TimelineEvent[], bets: TimelineEvent[], limit = Infinity): TimelineEvent[] {
  const ids = new Set(events.map((e) => e.market_id))
  return [...events, ...bets.filter((b) => !ids.has(b.market_id))]
    .sort((x, y) => (x.days_away ?? Infinity) - (y.days_away ?? Infinity))
    .slice(0, limit)
}
