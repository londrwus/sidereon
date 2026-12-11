import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { motion, useReducedMotion } from 'motion/react'
import { ArrowLeftIcon, BankIcon, ChartLineUpIcon, CheckIcon, ScalesIcon } from '@phosphor-icons/react'
import { Logo } from '@/components/brand/Logo'
import { compactUsd, num } from '@/lib/format'
import { cn } from '@/lib/utils'
import { ConnectOptions } from '../components/ConnectOptions'
import { DataSourceBadge } from '../components/Shell'
import { Disclaimer, GoldButton, GhostButton } from '../components/kit'
import { AssetLogo, venueLogo } from '../components/v2/AssetLogo'
import { useExplore, useLiveCount } from '../components/v2/TickerTape'
import { DUR, EASE, GrowBar, Orbit, Ticker } from '../motion'
import { DEMO_PERSONAS, personaName, usePortfolio } from '../store/portfolio'
import { PERSONAS, useUi, type Persona } from '../store/ui'

const PERSONA_ICON: Record<Persona, typeof ChartLineUpIcon> = { trader: ChartLineUpIcon, predictions: ScalesIcon, investor: BankIcon }

const ease = EASE
const item = { hidden: { opacity: 0, y: 12 }, show: { opacity: 1, y: 0, transition: { duration: DUR.enter, ease } } }
const fmtCount = (v: number) => num(Math.round(v))
const fmtVolume = (v: number) => compactUsd(v).replace('k', 'K')

function Steps({ connected }: { connected: number }) {
  const steps = ['Connect', 'Foresee', 'Act']
  const current = connected > 0 ? 1 : 0
  return (
    <ol className="flex items-center gap-3 text-[13px]">
      {steps.map((s, i) => (
        <li key={s} className="flex items-center gap-3">
          <span className={cn('flex items-center gap-2', i <= current ? 'text-text-light' : 'text-text-dim')}>
            <span
              className={cn(
                'grid size-[22px] place-items-center rounded-full border border-transparent font-mono text-[10.5px] transition-colors duration-[240ms]',
                i < current ? 'bg-up/15 text-up' : i === current ? 'bg-[#E3C79A] text-[#1A1208]' : 'border border-[#3A3835] text-text-dim',
              )}
            >
              {i < current ? <CheckIcon key="done" className="m-fade-in size-3" weight="bold" /> : i + 1}
            </span>
            {s}
          </span>
          {i < steps.length - 1 && (
            <span className="relative hidden h-px w-10 overflow-hidden bg-[#2A2724] sm:block">
              <GrowBar value={i < current ? 1 : 0} className="absolute inset-0 bg-up/50" />
            </span>
          )}
        </li>
      ))}
    </ol>
  )
}

/** The demo portfolios as small chips: logos + "Sam · $1.2k starter"; one click loads it and opens Today. */
function DemoChips() {
  const loadDemo = usePortfolio((s) => s.loadDemo)
  const demoLoading = usePortfolio((s) => s.demoLoading)
  const current = usePortfolio((s) => (s.isDemo ? s.demoPersona : null))
  const navigate = useNavigate()
  const [picked, setPicked] = useState<string | null>(null)
  return (
    <div className="flex flex-col gap-2.5">
      <div className="eyebrow text-[10px] text-text-dim">Or try a demo portfolio</div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 sm:gap-2.5">
        {DEMO_PERSONAS.map((d) => {
          const on = current === d.key
          const busy = demoLoading && picked === d.key
          return (
            <button
              key={d.key}
              type="button"
              disabled={demoLoading}
              onClick={async () => {
                setPicked(d.key)
                if (await loadDemo(d.key)) navigate('/app')
              }}
              className={cn(
                'm-press flex min-w-0 items-center gap-2.5 rounded-[10px] border px-3 py-2.5 text-left disabled:opacity-60',
                on ? 'border-[#8A6A3E] bg-[#1C1915]' : 'border-[#2A2724] bg-[#161514] hover:border-[#3A3835]',
              )}
            >
              <span className="flex shrink-0 -space-x-1.5">
                {d.symbols.slice(0, 3).map((sym) => (
                  <AssetLogo key={sym} symbol={sym} logoUrl={venueLogo(sym)} size={22} className="ring-2 ring-[#161514]" />
                ))}
              </span>
              <span className="min-w-0">
                <span className="block truncate text-[12.5px] leading-tight font-medium text-text-light">{d.name}</span>
                <span className="block truncate text-[11.5px] text-text-dim">{d.sub}</span>
              </span>
              {busy && <Orbit className="ml-auto shrink-0 text-text-dim" label="Loading" />}
            </button>
          )
        })}
      </div>
    </div>
  )
}

function ArtStats() {
  const live = useLiveCount()
  const { data } = useExplore({ sort: 'trending', limit: 100 })
  const volume = data?.markets.reduce((s, m) => s + (m.volume_usd || 0), 0) ?? 0
  const stats = [
    { k: 'live', v: live ? <Ticker value={live} format={fmtCount} flash memoryKey="onb-live" delay={0.3} /> : '—', l: 'live markets' },
    { k: 'vol', v: volume ? <Ticker value={volume} format={fmtVolume} memoryKey="onb-volume" delay={0.36} /> : '—', l: data && data.total > data.markets.length ? 'traded on the top 100' : 'traded on them' },
    { k: 'hedge', v: '0.4s', l: 'to protect on Solana' },
  ]
  return (
    <div className="flex gap-6 sm:gap-10">
      {stats.map((s) => (
        <div key={s.k}>
          <div className="font-display text-[26px] leading-none text-[#E8D2A8] tabular">{s.v}</div>
          <div className="mt-2 text-[11.5px] leading-snug text-[#C9C0B2] sm:text-[12px]">{s.l}</div>
        </div>
      ))}
    </div>
  )
}

export default function Onboarding() {
  const loadDemo = usePortfolio((s) => s.loadDemo)
  const demoLoading = usePortfolio((s) => s.demoLoading)
  const connected = usePortfolio((s) => s.portfolio?.accounts.length ?? 0)
  const isDemo = usePortfolio((s) => s.isDemo)
  const demoPersona = usePortfolio((s) => s.demoPersona)
  const exitDemo = usePortfolio((s) => s.exitDemo)
  const reloading = isDemo && connected > 0
  const demoName = personaName(reloading ? demoPersona : 'maya')
  const persona = useUi((s) => s.persona)
  const setPersona = useUi((s) => s.setPersona)
  const navigate = useNavigate()
  const reduceMotion = useReducedMotion()

  return (
    <div className="grid min-h-dvh grid-cols-[minmax(0,1fr)] bg-[#0E0D0C] lg:grid-cols-[minmax(420px,560px)_1fr]">
      <aside className="relative h-[300px] overflow-hidden lg:sticky lg:top-0 lg:h-dvh">
        <motion.img
          src="/assets/app/welcome.webp"
          alt=""
          initial={reduceMotion ? false : { scale: 1.04, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          transition={{ duration: DUR.data, ease }}
          className="absolute inset-0 size-full object-cover"
          width={1376}
          height={768}
          fetchPriority="high"
          decoding="async"
        />
        <div className="absolute inset-0 bg-gradient-to-b from-[#0E0D0C]/25 via-transparent to-[#0E0D0C]/90" />
        <div className="relative flex h-full flex-col justify-between p-6 lg:p-10">
          <Link to="/" className="text-[#FFF8EC]" aria-label="Sidereon">
            <Logo size={22} markClassName="text-gold-light" className="text-[16px]" />
          </Link>
          <motion.div initial={reduceMotion ? false : { opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, delay: 0.15, ease }} className="flex flex-col gap-6 lg:gap-9">
            <h2 className="max-w-[420px] font-display text-[30px] leading-[1.08] text-[#FFF8EC] lg:text-[46px]">See what’s coming for your money.</h2>
            <ArtStats />
          </motion.div>
        </div>
      </aside>

      <main className="flex min-w-0 justify-center px-5 py-10 sm:px-10 lg:justify-start lg:px-[72px] lg:py-[48px]">
        <motion.div initial={reduceMotion ? false : 'hidden'} animate="show" variants={{ show: { transition: { staggerChildren: 0.05, delayChildren: 0.05 } } }} className="flex w-full max-w-[740px] flex-col gap-7">
          <motion.div variants={item} className="flex flex-wrap items-center justify-between gap-3">
            <Steps connected={connected} />
            <div className="flex items-center gap-3">
              <DataSourceBadge />
              {connected > 0 && (
                <Link to="/app" className="m-fade-in inline-flex items-center gap-1 text-[13px] text-text-dim transition-colors hover:text-text-light">
                  <ArrowLeftIcon className="size-3.5" /> Back to Today
                </Link>
              )}
            </div>
          </motion.div>

          <motion.div variants={item} className="flex flex-col gap-2.5">
            <h1 className="font-display text-[38px] leading-[1.05] tracking-[-0.01em] text-text-light sm:text-[44px]">Connect your accounts</h1>
            <p className="text-[14.5px] text-text-dim">Read-only. We never hold your keys, and nothing moves without your signature.</p>
            {reloading && (
              <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-[10px] border border-[#3A3126] bg-[#1C1915] px-3.5 py-2.5 text-[13px] text-[#D6D1C9]">
                <span className="min-w-0 flex-1">
                  You’re looking at {personaName(demoPersona)}’s demo. Connect a wallet or account below and Sidereon switches to your own portfolio, or pick another demo.
                </span>
                <button
                  type="button"
                  onClick={() => void exitDemo().then((p) => p?.accounts.length && navigate('/app'))}
                  className="shrink-0 text-[13px] font-medium text-gold-light underline-offset-4 hover:underline"
                >
                  Leave the demo
                </button>
              </div>
            )}
          </motion.div>

          <motion.div variants={item} className="flex flex-col gap-2.5">
            <div className="eyebrow text-[10px] text-text-dim">What do you trade?</div>
            <div className="grid grid-cols-3 gap-2 sm:gap-2.5" role="radiogroup" aria-label="What do you trade?">
              {PERSONAS.map((p) => {
                const Icon = PERSONA_ICON[p.key]
                const on = persona === p.key
                return (
                  <button
                    key={p.key}
                    role="radio"
                    aria-checked={on}
                    onClick={() => setPersona(p.key)}
                    className={cn(
                      'm-lift m-press flex flex-col items-start gap-2 rounded-[10px] border p-3 text-left sm:flex-row sm:items-center sm:gap-3 sm:px-3.5 sm:py-3.5',
                      on ? 'border-[#8A6A3E] bg-[#1C1915]' : 'border-[#2A2724] bg-[#161514] hover:border-[#3A3835]',
                    )}
                  >
                    <span className={cn('grid size-9 shrink-0 place-items-center rounded-lg transition-colors duration-[240ms]', on ? 'bg-[#2E2518] text-gold-light' : 'bg-[#232120] text-[#BDB8AF]')}>
                      <Icon className="size-[18px]" />
                    </span>
                    <span className="min-w-0">
                      <span className="block text-[12.5px] leading-tight font-medium text-text-light sm:text-[14px]">{p.title}</span>
                      <span className="hidden truncate text-[12px] text-text-dim sm:block">{p.sub}</span>
                    </span>
                  </button>
                )
              })}
            </div>
          </motion.div>

          <motion.div variants={item}>
            <ConnectOptions />
          </motion.div>

          <motion.div variants={item}>
            <DemoChips />
          </motion.div>

          <motion.div
            variants={item}
            className="sticky bottom-0 z-10 -mx-5 flex items-center gap-2 border-t border-[#2A2724] bg-[#0E0D0C] px-5 py-3 sm:static sm:mx-0 sm:gap-4 sm:bg-transparent sm:px-0 sm:pt-5 sm:pb-0"
          >
            <div className="flex flex-1 items-center gap-3 sm:flex-none">
              <GhostButton
                size="lg"
                className="flex-1 sm:flex-none"
                loading={demoLoading}
                onClick={async () => {
                  if (await loadDemo(reloading ? (demoPersona ?? 'maya') : 'maya')) navigate('/app')
                }}
              >
                {reloading ? `Reload ${demoName}’s demo` : (
                  <span>
                    Try Maya’s demo<span className="hidden sm:inline"> portfolio</span>
                  </span>
                )}
              </GhostButton>
              <span className="hidden text-[12.5px] text-[#6B6862] md:inline">8 holdings · 4 accounts · no signup</span>
            </div>
            <GoldButton size="lg" className="flex-1 sm:ml-auto sm:flex-none" disabled={!connected} onClick={() => navigate('/app')}>
              {connected ? `See my next 90 days · ${connected}` : 'See my next 90 days'}
            </GoldButton>
          </motion.div>
          <motion.div variants={item}>
            <Disclaimer />
          </motion.div>
        </motion.div>
      </main>
    </div>
  )
}
