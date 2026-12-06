import { create } from 'zustand'
import type { AppNotification, Instrument, PlanStep } from '@/lib/types'
import { usePlan } from './plan'

export type Persona = 'trader' | 'predictions' | 'investor'

export const PERSONAS: { key: Persona; title: string; sub: string }[] = [
  { key: 'trader', title: 'Stocks & crypto', sub: 'Positions, P&L, perps' },
  { key: 'predictions', title: 'Prediction markets', sub: 'Odds, movers, my bets' },
  { key: 'investor', title: 'Long-term investing', sub: 'Net worth, protection' },
]

const PERSONA_KEY = 'sidereon.persona'

function readPersona(): Persona | null {
  try {
    const v = localStorage.getItem(PERSONA_KEY)
    return v === 'trader' || v === 'predictions' || v === 'investor' ? v : null
  } catch {
    return null
  }
}

interface UiState {
  paletteOpen: boolean
  chatOpen: boolean
  hedge: { marketId: string; instrument?: Instrument } | null
  attestOpen: boolean
  noWalletOpen: boolean
  /** what the user mostly trades (Welcome persona picker); shapes Home's emphasis */
  persona: Persona | null
  setPersona: (p: Persona) => void
  setNoWallet: (open: boolean) => void
  setPalette: (open: boolean) => void
  setChat: (open: boolean) => void
  openHedge: (marketId: string, instrument?: Instrument) => void
  closeHedge: () => void
  setAttest: (open: boolean) => void
  /** platform v3 (shell+today): the rebalance step whose "Show me" sheet is open (RebalanceSheet, global overlay) */
  rebalance: PlanStep | null
  openRebalance: (step: PlanStep) => void
  closeRebalance: () => void
}

export const useUi = create<UiState>((set) => ({
  paletteOpen: false,
  chatOpen: false,
  hedge: null,
  attestOpen: false,
  noWalletOpen: false,
  persona: readPersona(),
  setPersona: (persona) => {
    try {
      localStorage.setItem(PERSONA_KEY, persona)
    } catch {
      /* private mode */
    }
    set({ persona })
  },
  setNoWallet: (noWalletOpen) => set({ noWalletOpen }),
  setPalette: (paletteOpen) => set({ paletteOpen }),
  setChat: (chatOpen) => set({ chatOpen }),
  openHedge: (marketId, instrument) => set({ hedge: { marketId, instrument } }),
  closeHedge: () => set({ hedge: null }),
  setAttest: (attestOpen) => set({ attestOpen }),
  rebalance: null,
  openRebalance: (rebalance) => set({ rebalance }),
  closeRebalance: () => set({ rebalance: null }),
}))

// ------------------------------------------------------------------------------------------------ platform v3 (shell+today)

/** Explore paths (platform v3: markets live under Explore). */
export const explorePath = (marketId?: string | null) => (marketId ? `/app/explore/${encodeURIComponent(marketId)}` : '/app/explore')

/**
 * A plan step's button: protection opens the hedge ticket, a rebalance or add opens its "Show me" sheet, an upside
 * bet opens its market in Explore (the hedge ticket would quote the protective side, not the bet's).
 */
export function reviewStep(step: PlanStep) {
  const ui = useUi.getState()
  if (step.kind === 'rebalance' || step.kind === 'add') ui.openRebalance(step)
  else if ((step.kind === 'bet' || step.kind === 'gain') && step.market_id) {
    window.history.pushState({}, '', explorePath(step.market_id))
    window.dispatchEvent(new PopStateEvent('popstate'))
  } else if (step.kind === 'gain' && step.trade) ui.openRebalance(step)
  else if (step.market_id) ui.openHedge(step.market_id)
}

/**
 * Follow a notification's action (bell popover, Protect's list): open_plan -> Today's plan row, open_step -> the
 * step's review (hedge ticket / rebalance sheet), open_market -> Explore.
 */
export function followNotification(n: AppNotification, navigate: (to: string) => void) {
  const a = n.action
  if (!a) return
  if (a.type === 'open_market') return navigate(explorePath(a.market_id))
  if (a.type === 'open_step') {
    const step = usePlan.getState().plan?.steps.find((s) => s.id === a.step_id)
    if (step) return reviewStep(step)
    if (a.market_id) return useUi.getState().openHedge(a.market_id)
  }
  navigate('/app#plan')
}
