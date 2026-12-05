import { useState } from 'react'
import { CheckIcon, CopyIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { useBackend } from '@/lib/api'
import { cn } from '@/lib/utils'
import { Disclaimer, Eyebrow, PageHeader, Panel } from '../components/kit'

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

function CopyButton({ text }: { text: string }) {
  const [ok, setOk] = useState(false)
  return (
    <button
      onClick={() => {
        void navigator.clipboard.writeText(text)
        setOk(true)
        toast.success('Copied')
        setTimeout(() => setOk(false), 1400)
      }}
      className="btn btn-secondary h-8 px-3 text-[12px]"
    >
      {ok ? <CheckIcon className="size-3.5 text-up" /> : <CopyIcon className="size-3.5" />} {ok ? 'Copied' : 'Copy'}
    </button>
  )
}

export default function Developers() {
  const [tab, setTab] = useState<keyof typeof SNIPPETS>('Claude Code')
  const mode = useBackend((s) => s.mode)
  const health = useBackend((s) => s.health)
  return (
    <div className="flex flex-col gap-8">
      <PageHeader
        eyebrow="Developers · MCP · REST"
        title="One connection to your portfolio’s intelligence"
        sub="Use Sidereon from Claude, Cursor or any MCP client. The same tools power the in-app analyst — portfolio-aware, not just odds."
      />
      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 lg:grid-cols-[minmax(0,1fr)_420px]">
        <div className="flex flex-col gap-6">
          <Panel className="p-5 sm:p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <Eyebrow>MCP server · streamable HTTP</Eyebrow>
                <div className="mt-2 font-mono text-[15px] break-all text-gold-light">{MCP_URL}</div>
              </div>
              <CopyButton text={MCP_URL} />
            </div>
            <div className="mt-4 flex items-center gap-2 text-[12px] text-text-dim">
              <span className={cn('size-1.5 rounded-full', mode === 'live' ? 'bg-up' : 'bg-gold')} />
              {mode === 'live' ? `Backend online · ${health?.markets_indexed ?? 0} markets indexed · engine ${health?.engine ?? '—'}` : 'Backend offline — start it to use MCP'}
            </div>
          </Panel>

          <Panel className="overflow-hidden">
            <div className="flex gap-1 overflow-x-auto border-b border-[#2A2724] p-2.5" role="tablist">
              {(Object.keys(SNIPPETS) as (keyof typeof SNIPPETS)[]).map((k) => (
                <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={cn('h-8 shrink-0 rounded-md px-3 text-[13px] transition-colors', tab === k ? 'bg-[#2A2826] text-text-light' : 'text-text-dim hover:text-text-light')}>
                  {k}
                </button>
              ))}
            </div>
            <div className="bg-[#0E0D0C] p-5">
              <div className="mb-3 flex items-center justify-between">
                <span className="font-mono text-[11px] text-[#5E5B56]"># {FILES[tab]}</span>
                <CopyButton text={SNIPPETS[tab]} />
              </div>
              <pre className="overflow-x-auto font-mono text-[12.5px] leading-relaxed whitespace-pre text-[#E3C79A]">{SNIPPETS[tab]}</pre>
            </div>
            <div className="border-t border-[#2A2724] px-5 py-4 text-[12.5px] text-text-dim">
              Then ask: <span className="text-[#D8D4CC]">“What’s the biggest risk to my money this month?”</span> — your AI calls <code className="font-mono text-gold-light">get_event_risks</code> and{' '}
              <code className="font-mono text-gold-light">quote_hedge</code>.
            </div>
          </Panel>

          <div>
            <Eyebrow className="mb-3">Tools</Eyebrow>
            <Panel className="divide-y divide-[#211F1D] px-5">
              {TOOLS.map(([n, d]) => (
                <div key={n} className="flex flex-col gap-1 py-3.5 sm:flex-row sm:items-baseline sm:gap-6">
                  <code className="w-56 shrink-0 font-mono text-[13px] text-gold-light">{n}</code>
                  <span className="text-[13px] text-text-dim">{d}</span>
                </div>
              ))}
            </Panel>
          </div>
        </div>
        <div className="flex flex-col gap-3">
          <Eyebrow>REST endpoints</Eyebrow>
          <Panel className="p-2">
            {ENDPOINTS.map(([m, p]) => (
              <div key={p} className="flex items-center gap-3 rounded-md px-3 py-2 hover:bg-white/[0.02]">
                <span className={cn('w-11 shrink-0 font-mono text-[10.5px]', m === 'GET' ? 'text-up' : 'text-gold')}>{m}</span>
                <code className="truncate font-mono text-[12.5px] text-[#D8D4CC]">{p}</code>
              </div>
            ))}
          </Panel>
          <p className="text-[12px] leading-relaxed text-text-dim">
            Every request carries an <code className="font-mono text-gold-light">X-Sidereon-Session</code> header (a UUID) — no login for the demo. Shapes are documented in{' '}
            <code className="font-mono">docs/ARCHITECTURE.md</code>.
          </p>
        </div>
      </div>
      <Disclaimer />
    </div>
  )
}
