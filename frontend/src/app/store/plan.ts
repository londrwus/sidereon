// Platform v3 data stores (docs/PLATFORM_V3.md): Sidereon's plan and Autopilot (rules + notifications). Cached per
// portfolio so revisiting Today / Protect makes no request; `refresh` forces one.
import { create } from 'zustand'
import { v3Api } from '@/lib/api'
import type { AppNotification, AutopilotRule, AutopilotRuleInput, PlanResponse } from '@/lib/types'
import { portfolioKeyNow } from '../hooks/useWhatIf'

type Status = 'idle' | 'loading' | 'ready' | 'error'

/** The plan is rebuilt server-side when prices or odds move; refetch in the background after this. */
const PLAN_TTL_MS = 5 * 60_000

interface PlanState {
  plan: PlanResponse | null
  status: Status
  error: string | null
  /** portfolio key + horizon + coverage the cached plan was computed for */
  key: string | null
  at: number
  /** step ids the user dismissed ("Not now") this session */
  dismissed: string[]
  load: (opts?: { horizon_days?: number; coverage?: number; force?: boolean }) => Promise<void>
  dismiss: (stepId: string) => void
  reset: () => void
}

let planSeq = 0
/** Every plan fetched this session by key: Today (coverage 0.5) and Protect (its own cover) swap without a request. */
const planCache = new Map<string, { plan: PlanResponse; at: number }>()

export const usePlan = create<PlanState>((set, get) => ({
  plan: null,
  status: 'idle',
  error: null,
  key: null,
  at: 0,
  dismissed: [],
  load: async ({ horizon_days = 90, coverage, force = false } = {}) => {
    const pk = portfolioKeyNow()
    if (!pk) return
    const key = `${pk}|${horizon_days}|${coverage ?? 'auto'}`
    const s = get()
    if (!force && s.key === key && s.plan && Date.now() - s.at < PLAN_TTL_MS) return
    if (!force && s.key === key && s.status === 'loading') return
    const hit = planCache.get(key)
    if (!force && hit && Date.now() - hit.at < PLAN_TTL_MS) {
      ++planSeq
      set({ plan: hit.plan, status: 'ready', error: null, key, at: hit.at })
      return
    }
    if (force) planCache.clear()
    const seq = ++planSeq
    set({ status: s.plan && s.key === key ? 'ready' : 'loading', error: null, key })
    try {
      const plan = await v3Api.plan({ horizon_days, coverage })
      const at = Date.now()
      planCache.set(key, { plan, at })
      if (seq === planSeq) set({ plan, status: 'ready', at })
    } catch (e) {
      if (seq === planSeq) set({ status: 'error', error: e instanceof Error ? e.message : 'Could not build the plan.' })
    }
  },
  dismiss: (stepId) => set((s) => ({ dismissed: s.dismissed.includes(stepId) ? s.dismissed : [...s.dismissed, stepId] })),
  reset: () => {
    planCache.clear()
    set({ plan: null, status: 'idle', error: null, key: null, at: 0, dismissed: [] })
  },
}))

/** Autopilot runs its rules at most this often from the client (the server also evaluates on GET /notifications). */
const RUN_EVERY_MS = 10 * 60_000

interface AutopilotState {
  rules: AutopilotRule[]
  notifications: AppNotification[]
  status: Status
  lastRun: number
  /** rules + notifications; runs the rules first when the last client run is older than RUN_EVERY_MS */
  load: (opts?: { force?: boolean }) => Promise<void>
  create: (input: AutopilotRuleInput) => Promise<AutopilotRule>
  update: (id: string, patch: Partial<AutopilotRuleInput>) => Promise<void>
  remove: (id: string) => Promise<void>
  markRead: (ids?: string[]) => Promise<void>
}

export const useAutopilot = create<AutopilotState>((set, get) => ({
  rules: [],
  notifications: [],
  status: 'idle',
  lastRun: 0,
  load: async ({ force = false } = {}) => {
    const s = get()
    if (s.status === 'loading') return
    if (!force && s.status === 'ready' && Date.now() - s.lastRun < RUN_EVERY_MS) return
    set({ status: s.status === 'ready' ? 'ready' : 'loading' })
    try {
      if (force || Date.now() - s.lastRun >= RUN_EVERY_MS) await v3Api.runAutopilot().catch(() => undefined)
      const [rules, notifications] = await Promise.all([v3Api.rules(), v3Api.notifications()])
      set({ rules, notifications, status: 'ready', lastRun: Date.now() })
    } catch {
      set({ status: 'error' })
    }
  },
  create: async (input) => {
    const rule = await v3Api.createRule(input)
    set((s) => ({ rules: [...s.rules, rule] }))
    return rule
  },
  update: async (id, patch) => {
    // optimistic toggle; the server's decorated rule replaces it
    set((s) => ({ rules: s.rules.map((r) => (r.id === id ? { ...r, ...patch } : r)) }))
    const rule = await v3Api.updateRule(id, patch)
    set((s) => ({ rules: s.rules.map((r) => (r.id === id ? rule : r)) }))
  },
  remove: async (id) => {
    set((s) => ({ rules: s.rules.filter((r) => r.id !== id) }))
    await v3Api.deleteRule(id)
  },
  markRead: async (ids) => {
    set((s) => ({ notifications: s.notifications.map((n) => (!ids || ids.includes(n.id) ? { ...n, read: true } : n)) }))
    await v3Api.markRead(ids)
  },
}))

export const unreadCount = (ns: AppNotification[]) => ns.reduce((n, x) => n + (x.read ? 0 : 1), 0)

