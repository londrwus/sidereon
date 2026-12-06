// "Show me" on a rebalance step: the trade in numbers (logo pair, sell -> into, weight before/after, bad case bars) and
// a link to the broker. Sidereon never places it. Mounted once by AppRoot's overlays (useUi().rebalance).
import { ArrowRightIcon, ArrowUpRightIcon, XIcon } from '@phosphor-icons/react'
import { Popup, PopupContent, PopupDescription, PopupTitle } from '@/components/ui/popup'
import { usd } from '@/lib/format'
import type { PlanStep } from '@/lib/types'
import { cn } from '@/lib/utils'
import { GrowBar } from '../../motion'
import { useUi } from '../../store/ui'
import { AssetLogo, venueLogo } from '../v2/AssetLogo'

const BROKER_URL: [RegExp, string][] = [
  [/trading\s*212/i, 'https://app.trading212.com'],
  [/interactive|ibkr/i, 'https://www.interactivebrokers.com/portal'],
  [/alpaca/i, 'https://app.alpaca.markets'],
  [/tradier/i, 'https://dash.tradier.com'],
  [/etoro/i, 'https://www.etoro.com/portfolio'],
  [/coinbase/i, 'https://www.coinbase.com/assets'],
  [/binance/i, 'https://www.binance.com/en/my/wallet/account/main'],
  [/kraken/i, 'https://pro.kraken.com'],
  [/okx/i, 'https://www.okx.com/trade-spot'],
  [/bybit/i, 'https://www.bybit.com/en/trade/spot'],
  [/phantom|solflare|backpack|solana|wallet/i, 'https://jup.ag'],
]

const brokerUrl = (label?: string | null) => BROKER_URL.find(([re]) => re.test(label ?? ''))?.[1] ?? null
const pct0 = (v: number) => `${Math.round(v * 100)}%`

function Bars({ rows, scale }: { rows: { k: string; v: number; label: string; tone: string; text: string }[]; scale: number }) {
  return (
    <div className="space-y-2.5">
      {rows.map((r, i) => (
        <div key={r.k} className="grid grid-cols-[52px_minmax(0,1fr)_84px] items-center gap-3">
          <span className="font-mono text-[9.5px] tracking-[0.08em] text-[#6B6862]">{r.k}</span>
          <div className="relative h-2 overflow-hidden rounded-full bg-[#24221F]">
            <GrowBar value={Math.min(1, Math.abs(r.v) / scale)} i={i} className={cn('absolute inset-0 rounded-full', r.tone)} />
          </div>
          <span className={cn('tabular text-right font-mono text-[12.5px]', r.text)}>{r.label}</span>
        </div>
      ))}
    </div>
  )
}

function Body({ step, close }: { step: PlanStep; close: () => void }) {
  const t = step.trade
  const from = t?.symbol ?? step.symbol ?? step.symbols[0] ?? ''
  const into = t?.into ?? 'USDC'
  const account = t?.account_label ?? null
  const url = brokerUrl(account)
  const logo = venueLogo(account)
  const scale = Math.max(1, Math.abs(step.before.bad_case_usd), Math.abs(step.after.bad_case_usd))
  return (
    <>
      <div
        className="relative shrink-0 overflow-hidden px-6 pt-6 pb-5"
        style={{
          background: 'radial-gradient(80% 140% at 80% 0%, rgba(122,82,48,0.28), rgba(122,82,48,0) 70%)',
        }}
      >
        <button
          onClick={close}
          className="absolute top-4 right-4 grid size-8 place-items-center rounded-[8px] text-text-dim transition-colors hover:bg-white/5 hover:text-text-light"
          aria-label="Close"
        >
          <XIcon className="size-4" />
        </button>
        <div className="flex items-center gap-4">
          <AssetLogo symbol={from} size={56} />
          <ArrowRightIcon className="size-5 text-[#A9A49B]" />
          <AssetLogo symbol={into} assetClass="stablecoin" size={56} />
        </div>
        <div className="mt-4 font-mono text-[10px] tracking-[0.1em] text-gold uppercase">Rebalance{account ? ` · ${account}` : ''}</div>
        <PopupTitle className="mt-1 font-display text-[28px] leading-tight font-normal text-text-light">{step.title}</PopupTitle>
        <PopupDescription className="mt-1 font-mono text-[10.5px] tracking-[0.08em] text-[#8C8880] uppercase">{step.caption}</PopupDescription>
      </div>

      <div className="shrink-0 space-y-6 px-6 py-5">
        <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-3 rounded-[12px] border border-[#2A2724] bg-[#161514] px-5 py-4">
          <div>
            <div className="font-mono text-[9.5px] tracking-[0.1em] text-[#8C8880]">SELL {from}</div>
            <div className="tabular mt-1.5 font-display text-[30px] leading-none text-text-light">{usd(t?.amount_usd ?? 0)}</div>
          </div>
          <ArrowRightIcon className="size-4 text-[#8C8880]" />
          <div className="text-right">
            <div className="font-mono text-[9.5px] tracking-[0.1em] text-[#8C8880]">INTO {into}</div>
            <div className="tabular mt-1.5 font-display text-[30px] leading-none text-gold-light">{usd(t?.amount_usd ?? 0)}</div>
          </div>
        </div>

        {t && (
          <div className="space-y-3">
            <div className="font-mono text-[10px] tracking-[0.1em] text-[#8C8880]">{from} SHARE OF YOUR MONEY</div>
            <Bars
              scale={Math.max(t.from_weight, t.to_weight, 0.01)}
              rows={[
                {
                  k: 'NOW',
                  v: t.from_weight,
                  label: pct0(t.from_weight),
                  tone: 'bg-[#8C8880]',
                  text: 'text-text-light',
                },
                {
                  k: 'AFTER',
                  v: t.to_weight,
                  label: pct0(t.to_weight),
                  tone: 'bg-[#E3C79A]',
                  text: 'text-gold-light',
                },
              ]}
            />
          </div>
        )}

        <div className="space-y-3">
          <div className="font-mono text-[10px] tracking-[0.1em] text-[#8C8880]">BAD CASE · 1 IN 20</div>
          <Bars
            scale={scale}
            rows={[
              {
                k: 'NOW',
                v: step.before.bad_case_usd,
                label: usd(step.before.bad_case_usd),
                tone: 'bg-[#D9775C]',
                text: 'text-down',
              },
              {
                k: 'AFTER',
                v: step.after.bad_case_usd,
                label: usd(step.after.bad_case_usd),
                tone: 'bg-[#E3C79A]',
                text: 'text-gold-light',
              },
            ]}
          />
        </div>

        <div className="grid grid-cols-3 gap-3">
          {[
            {
              k: 'BETTER BAD CASE',
              v: usd(step.gain_usd, { sign: true }),
              c: 'text-up',
            },
            {
              k: '−10% CHANCE',
              v: `${pct0(step.before.prob_loss_10pct)} → ${pct0(step.after.prob_loss_10pct)}`,
              c: 'text-text-light',
            },
            { k: 'COST', v: usd(step.cost_usd), c: 'text-text-light' },
          ].map((s) => (
            <div key={s.k} className="min-w-0 rounded-[10px] border border-[#24221F] bg-[#141312] px-3 py-3">
              <div className="truncate font-mono text-[9px] tracking-[0.1em] text-[#8C8880]">{s.k}</div>
              <div className={cn('tabular mt-1.5 truncate font-display text-[19px] leading-none', s.c)}>{s.v}</div>
            </div>
          ))}
        </div>
      </div>

      <div className="sticky bottom-0 mt-auto space-y-2.5 border-t border-line-dark bg-[#121110] px-6 py-5">
        <div className="flex gap-2">
          {url ? (
            <a href={url} target="_blank" rel="noreferrer" className="btn btn-lg btn-accent flex-1">
              {logo && <img src={logo} alt="" width={20} height={20} className="size-5 rounded-full" />}
              Open {account ?? 'your broker'} <ArrowUpRightIcon />
            </a>
          ) : (
            <button className="btn btn-lg btn-accent flex-1" onClick={close}>
              Got it
            </button>
          )}
          <button className="btn btn-lg btn-secondary-dark" onClick={close}>
            Not now
          </button>
        </div>
        <p className="text-center font-mono text-[10px] tracking-[0.08em] text-[#6B6862]">YOU PLACE IT · SIDEREON NEVER TRADES</p>
      </div>
    </>
  )
}

export function RebalanceSheet() {
  const step = useUi((s) => s.rebalance)
  const close = useUi((s) => s.closeRebalance)
  return (
    <Popup open={!!step} onOpenChange={(o) => !o && close()}>
      <PopupContent className="sm:max-w-[480px]">{step && <Body step={step} close={close} />}</PopupContent>
    </Popup>
  )
}

export default RebalanceSheet
