import { create } from 'zustand'
import type { Instrument } from '@/lib/types'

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
}))
