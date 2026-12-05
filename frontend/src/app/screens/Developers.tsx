import { useEffect, useId, useRef, useState, type CSSProperties } from 'react'
import { motion } from 'motion/react'
import { CheckIcon, CopyIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { useBackend } from '@/lib/api'
import { cn } from '@/lib/utils'
import { Disclaimer, Eyebrow, PageHeader, Panel } from '../components/kit'
import { DUR, EASE, LivePulse, Stagger, StaggerItem, iVar, useFirstVisit } from '../motion'

const MCP_URL = `${import.meta.env.DEV || typeof window === 'undefined' ? 'http://localhost:8000' : window.location.origin}/mcp`

const SNIPPETS = {
  'Claude Code': `claude mcp add --transport http sidereon ${MCP_URL}`,
  'Claude Desktop': JSON.stringify({ mcpServers: { sidereon: { command: 'npx', args: ['-y', 'mcp-remote', MCP_URL] } } }, null, 2),
  Cursor: JSON.stringify({ mcpServers: { sidereon: { url: MCP_URL } } }, null, 2),
} as const

const FILES: Record<keyof typeof SNIPPETS, string> = {
  'Claude Code': 'terminal',
  'Claude Desktop': 'claude_desktop_config.json',
  Cursor: '~/.cursor/mcp.json',
}

const TOOLS = [
  ['get_portfolio', 'Holdings, weights and accounts for the current session.'],
  ['get_event_risks', 'Events that move the portfolio, with if-YES / if-NO impact per holding.'],
  ['search_markets', 'Search live Polymarket and Kalshi markets.'],
  ['simulate_portfolio', 'Monte Carlo futures with optional probability overrides (what-ifs).'],
  ['quote_hedge', 'Size a hedge with an outcome token or a Phoenix perp.'],
  ['analyze_belief', 'Compare a typed belief with market odds; EV and a Kelly-capped stake.'],
  ['get_allocation_suggestions', 'Trims, adds and hedges that cut tail risk the most.'],
]

const ENDPOINTS = [
  ['GET', '/api/portfolio'],
  ['POST', '/api/portfolio/demo'],
  ['POST', '/api/accounts/connect'],
  ['POST', '/api/accounts/import-csv'],
  ['GET', '/api/portfolio/history?range=1M'],
  ['GET', '/api/markets/explore?sort=movers'],
  ['GET', '/api/markets/categories'],
  ['GET', '/api/markets/search?q='],
  ['GET', '/api/markets/{id}/history'],
  ['GET', '/api/risk/events'],
  ['POST', '/api/risk/simulate'],
  ['GET', '/api/risk/allocation'],
  ['POST', '/api/hedge/quote'],
  ['POST', '/api/hedge/transaction'],
  ['POST', '/api/ask/belief'],
  ['POST', '/api/chat  (SSE)'],
  ['POST', '/api/attest'],
  ['GET', '/api/brief'],
]

/** Icon swap with a small pop (scale + fade, 240 ms); keyed so each state change plays once. */
const iconPop = { initial: { opacity: 0, scale: 0.6 }, animate: { opacity: 1, scale: 1 }, transition: { duration: DUR.ui, ease: EASE } } as const

function CopyButton({ text }: { text: string }) {
  const [ok, setOk] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => () => clearTimeout(timer.current), [])
  return (
    <button
      onClick={() => {
        void navigator.clipboard.writeText(text)
        setOk(true)
        toast.success('Copied')
        clearTimeout(timer.current)
        timer.current = setTimeout(() => setOk(false), 1400)
      }}
      className="btn btn-secondary m-press h-8 px-3 text-[12px]"
    >
      <motion.span key={ok ? 'ok' : 'copy'} {...(ok ? iconPop : { initial: false })} className="inline-grid place-items-center">
        {ok ? <CheckIcon className="size-3.5 text-up" /> : <CopyIcon className="size-3.5" />}
      </motion.span>{' '}
      {ok ? 'Copied' : 'Copy'}
    </button>
  )
}

export default function Developers() {
  const [tab, setTab] = useState<keyof typeof SNIPPETS>('Claude Code')
  const mode = useBackend((s) => s.mode)
  const health = useBackend((s) => s.health)
  const pill = useId()
  // tool / endpoint rows cascade in (CSS, first visit only; the 18 endpoints step for the first 12, the rest land together)
  const first = useFirstVisit('developers-rows')
  const rowCls = first ? 'm-enter' : undefined
  const rowStyle = (i: number, delayMs: number) => (first ? iVar(i, { ['--m-delay' as string]: `${delayMs}ms` } as CSSProperties) : undefined)
  return (
    // header -> MCP panel -> snippets -> tools, REST column alongside; first visit of the session only
    <Stagger once="developers" className="flex flex-col gap-8">
      <StaggerItem i={0}>
        <PageHeader
          animate={false}
          eyebrow="Developers · MCP · REST"
          title="One connection to your portfolio’s intelligence"
          sub="Use Sidereon from Claude, Cursor or any MCP client. The same tools power the in-app analyst — portfolio-aware, not just odds."
        />
      </StaggerItem>
      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 lg:grid-cols-[minmax(0,1fr)_420px]">
        <div className="flex flex-col gap-6">
          <StaggerItem i={1}>
            <Panel className="p-5 sm:p-6">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <Eyebrow>MCP server · streamable HTTP</Eyebrow>
                  <div className="mt-2 font-mono text-[15px] break-all text-gold-light">{MCP_URL}</div>
                </div>
                <CopyButton text={MCP_URL} />
              </div>
              <div className="mt-4 flex items-center gap-2 text-[12px] text-text-dim">
                {/* live: CSS pulse that pauses offscreen / on a hidden tab; offline: static dot */}
                {mode === 'live' ? <LivePulse label={null} /> : <span className="size-1.5 rounded-full bg-gold" />}
                {mode === 'live' ? `Backend online · ${health?.markets_indexed ?? 0} markets indexed · engine ${health?.engine ?? '—'}` : 'Backend offline — start it to use MCP'}
              </div>
            </Panel>
          </StaggerItem>

          <StaggerItem i={2}>
            <Panel className="overflow-hidden">
              <div className="flex gap-1 overflow-x-auto border-b border-[#2A2724] p-2.5" role="tablist">
                {(Object.keys(SNIPPETS) as (keyof typeof SNIPPETS)[]).map((k) => (
                  <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={cn('relative h-8 shrink-0 rounded-md px-3 text-[13px] transition-colors', tab === k ? 'text-text-light' : 'text-text-dim hover:text-text-light')}>
                    {/* shared-layout pill: slides between the three tabs (small bar, transform-only projection) */}
                    {tab === k && <motion.span layoutId={`dev-tab${pill}`} className="absolute inset-0 rounded-md bg-[#2A2826]" transition={{ duration: DUR.ui, ease: EASE }} />}
                    <span className="relative">{k}</span>
                  </button>
                ))}
              </div>
              <div className="bg-[#0E0D0C] p-5">
                <div className="mb-3 flex items-center justify-between">
                  <span key={FILES[tab]} className="m-fade-in font-mono text-[11px] text-[#5E5B56]"># {FILES[tab]}</span>
                  <CopyButton text={SNIPPETS[tab]} />
                </div>
                {/* keyed by tab: the new snippet fades in (240 ms) instead of swapping abruptly */}
                <pre key={tab} className="m-fade-in overflow-x-auto font-mono text-[12.5px] leading-relaxed whitespace-pre text-[#E3C79A]">
                  {SNIPPETS[tab]}
                </pre>
              </div>
              <div className="border-t border-[#2A2724] px-5 py-4 text-[12.5px] text-text-dim">
                Then ask: <span className="text-[#D8D4CC]">“What’s the biggest risk to my money this month?”</span> — your AI calls <code className="font-mono text-gold-light">get_event_risks</code> and{' '}
                <code className="font-mono text-gold-light">quote_hedge</code>.
              </div>
            </Panel>
          </StaggerItem>

          <StaggerItem i={3}>
            <Eyebrow className="mb-3">Tools</Eyebrow>
            <Panel className="divide-y divide-[#211F1D] px-5">
              {TOOLS.map(([n, d], i) => (
                <div key={n} style={rowStyle(i, 260)} className={cn('flex flex-col gap-1 py-3.5 sm:flex-row sm:items-baseline sm:gap-6', rowCls)}>
                  <code className="w-56 shrink-0 font-mono text-[13px] text-gold-light">{n}</code>
                  <span className="text-[13px] text-text-dim">{d}</span>
                </div>
              ))}
            </Panel>
          </StaggerItem>
        </div>
        <StaggerItem i={2} className="flex flex-col gap-3">
          <Eyebrow>REST endpoints</Eyebrow>
          <Panel className="p-2">
            {ENDPOINTS.map(([m, p], i) => (
              <div key={p} style={rowStyle(i, 180)} className={cn('flex items-center gap-3 rounded-md px-3 py-2 transition-colors hover:bg-white/[0.02]', rowCls)}>
                <span className={cn('w-11 shrink-0 font-mono text-[10.5px]', m === 'GET' ? 'text-up' : 'text-gold')}>{m}</span>
                <code className="truncate font-mono text-[12.5px] text-[#D8D4CC]">{p}</code>
              </div>
            ))}
          </Panel>
          <p className="text-[12px] leading-relaxed text-text-dim">
            Every request carries an <code className="font-mono text-gold-light">X-Sidereon-Session</code> header (a UUID) — no login for the demo. Shapes are documented in{' '}
            <code className="font-mono">docs/ARCHITECTURE.md</code>.
          </p>
        </StaggerItem>
      </div>
      <StaggerItem i={4}>
        <Disclaimer />
      </StaggerItem>
    </Stagger>
  )
}
