import { create } from 'zustand'
import { chatStream } from '@/lib/api'
import type { ChatMessage } from '@/lib/types'

export interface ToolCall {
  name: string
  input?: unknown
  preview?: string
}

export interface ChatTurn {
  id: string
  role: 'user' | 'assistant'
  content: string
  tools: ToolCall[]
  status: 'streaming' | 'done' | 'error'
  error?: string
}

interface ChatState {
  turns: ChatTurn[]
  streaming: boolean
  send: (text: string) => Promise<void>
  /** fill the composer from elsewhere (event cards, follow-ups) */
  draft: string
  setDraft: (text: string) => void
  stop: () => void
  clear: () => void
}

let ctrl: AbortController | null = null
const id = () => Math.random().toString(36).slice(2, 10)

export const useChat = create<ChatState>((set, get) => ({
  turns: [],
  streaming: false,
  draft: '',
  setDraft: (draft) => set({ draft }),

  send: async (text) => {
    const q = text.trim()
    if (!q || get().streaming) return
    const user: ChatTurn = { id: id(), role: 'user', content: q, tools: [], status: 'done' }
    const bot: ChatTurn = { id: id(), role: 'assistant', content: '', tools: [], status: 'streaming' }
    const history: ChatMessage[] = [...get().turns.filter((t) => t.status !== 'error' && t.content), user].map((t) => ({ role: t.role, content: t.content }))
    set((s) => ({ turns: [...s.turns, user, bot], streaming: true }))
    const patch = (fn: (t: ChatTurn) => ChatTurn) => set((s) => ({ turns: s.turns.map((t) => (t.id === bot.id ? fn(t) : t)) }))
    // Text deltas are buffered and committed once per frame, not once per token.
    let pending = ''
    let frame = 0
    const flush = () => {
      if (frame) cancelAnimationFrame(frame)
      frame = 0
      if (!pending) return
      const delta = pending
      pending = ''
      patch((t) => ({ ...t, content: t.content + delta }))
    }
    ctrl = new AbortController()
    try {
      for await (const ev of chatStream(history, ctrl.signal)) {
        if (ev.type === 'text') {
          pending += ev.delta
          if (!frame) frame = requestAnimationFrame(flush)
          continue
        }
        flush()
        if (ev.type === 'tool') patch((t) => ({ ...t, tools: [...t.tools, { name: ev.name, input: ev.input, preview: ev.result_preview }] }))
        else if (ev.type === 'error') patch((t) => ({ ...t, status: 'error', error: ev.message }))
        else if (ev.type === 'done') break
      }
      flush()
      patch((t) => (t.status === 'streaming' ? { ...t, status: 'done' } : t))
    } catch {
      flush()
      patch((t) => ({ ...t, status: ctrl?.signal.aborted ? 'done' : 'error', error: ctrl?.signal.aborted ? undefined : 'Something went wrong.' }))
    } finally {
      ctrl = null
      set({ streaming: false })
    }
  },

  stop: () => ctrl?.abort(),
  clear: () => {
    ctrl?.abort()
    set({ turns: [], streaming: false })
  },
}))
