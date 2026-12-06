import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  ArrowUpRightIcon,
  CheckIcon,
  FileArrowUpIcon,
  QuestionIcon,
  SealCheckIcon,
  SealWarningIcon,
  XIcon,
} from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { shortAddress, usd } from '@/lib/format'
import { receiptsApi, verifyPath, type Cluster, type ReceiptSummary, type Verification } from '@/lib/receipts'
import { Eyebrow, PageHeader, Panel, ProbBar, Shimmer } from '../components/kit'
import { Orbit } from '../motion/Loader'

const SWATCH = ['#E3C79A', '#C69A5B', '#8A5E34', '#B8B2A7', '#6B6862', '#3A3835']

const VERDICT: Record<Verification['status'], { title: string; sub: string; tone: 'up' | 'down' | 'dim' }> = {
  match: { title: 'Real receipt. Untouched.', sub: 'The numbers below are exactly what was stamped.', tone: 'up' },
  mismatch: { title: 'This receipt does not match.', sub: 'Something changed after it was stamped.', tone: 'down' },
  unknown: { title: 'The stamp is real.', sub: 'Add the receipt file to check every number.', tone: 'dim' },
  not_a_receipt: { title: 'No Sidereon receipt here.', sub: 'This transaction has no risk stamp.', tone: 'dim' },
  not_found: { title: 'Transaction not found.', sub: 'Check the signature and the network.', tone: 'dim' },
}

const when = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '—'

function Seal({ status }: { status: Verification['status'] }) {
  const tone = VERDICT[status].tone
  const Icon = status === 'match' ? SealCheckIcon : status === 'mismatch' ? SealWarningIcon : QuestionIcon
  return (
    <span
      className={cn(
        'm-enter flex size-[88px] shrink-0 items-center justify-center rounded-full border',
        tone === 'up' && 'border-[#3E5A3B] bg-[#151B14] text-up',
        tone === 'down' && 'border-[#6E3426] bg-[#1F1512] text-down',
        tone === 'dim' && 'border-[#2A2724] bg-[#121110] text-text-dim',
      )}
    >
      <Icon weight="fill" className="size-11" />
    </span>
  )
}

function Stat({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Eyebrow>{label}</Eyebrow>
      <span className={cn('truncate font-display text-[26px] leading-none text-text-light', className)}>{children}</span>
    </div>
  )
}

function Holdings({ rows }: { rows: [string, number][] }) {
  const sorted = [...rows].sort((a, b) => b[1] - a[1])
  const top = sorted.slice(0, 5)
  const rest = sorted.slice(5).reduce((s, r) => s + r[1], 0)
  const parts: [string, number][] = rest > 0.001 ? [...top, ['Other', rest]] : top
  return (
    <div className="flex flex-col gap-3">
      <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-[#2C2C2C]">
        {parts.map(([s, w], i) => (
          <span key={`${s}-${i}`} style={{ width: `${w * 100}%`, background: SWATCH[i % SWATCH.length] }} className="h-full" />
        ))}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1.5 font-mono text-[11px] text-text-dim">
        {parts.map(([s, w], i) => (
          <span key={`${s}-${i}`} className="flex items-center gap-1.5">
            <span className="size-2 rounded-full" style={{ background: SWATCH[i % SWATCH.length] }} />
            {s} {(w * 100).toFixed(0)}%
          </span>
        ))}
      </div>
    </div>
  )
}

function Snapshot({ v }: { v: Verification }) {
  const s: ReceiptSummary = v.summary ?? {}
  const m = v.memo_fields
  const value = s.total_value_usd ?? m?.v
  const bad = s.var95_usd ?? m?.var95
  const horizon = s.horizon_days ?? m?.h ?? 90
  const events: { id: string; p: number; q?: string }[] = s.top_events?.length ? s.top_events : (m?.events ?? [])
  return (
    <div className="flex flex-col gap-6">
      <div className="grid grid-cols-2 gap-5 sm:grid-cols-3">
        <Stat label="Portfolio">{value != null ? usd(value) : '—'}</Stat>
        <Stat label={`Bad case · ${horizon}d`} className="text-down">
          {bad != null ? `−${usd(bad)}` : '—'}
        </Stat>
        {s.prob_loss_10pct != null && <Stat label="Chance of −10%">{Math.round(s.prob_loss_10pct * 100)}%</Stat>}
      </div>
      {s.holdings?.length ? <Holdings rows={s.holdings} /> : null}
      {events.length > 0 && (
        <div className="flex flex-col gap-3">
          <Eyebrow>Events it priced in</Eyebrow>
          {events.slice(0, 5).map((e) => (
            <div key={e.id} className="flex flex-col gap-1.5">
              <div className="flex items-baseline justify-between gap-3 text-[13.5px]">
                <span className="truncate text-text-light">{e.q || e.id}</span>
                <span className="shrink-0 font-mono text-gold-light">{Math.round(e.p * 100)}%</span>
              </div>
              <ProbBar value={e.p} />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default function Verify() {
  const { signature: param } = useParams()
  const [search] = useSearchParams()
  const navigate = useNavigate()
  const cluster: Cluster = search.get('cluster') === 'mainnet-beta' ? 'mainnet-beta' : 'devnet'
  const [input, setInput] = useState(param ?? '')
  const [res, setRes] = useState<Verification | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const check = (p: Promise<Verification>) => {
    setBusy(true)
    setErr(null)
    p.then(setRes)
      .catch((e: unknown) => {
        setRes(null)
        setErr(e instanceof Error ? e.message : 'Could not check the receipt.')
      })
      .finally(() => setBusy(false))
  }

  useEffect(() => {
    if (!param) return setRes(null)
    setInput(param)
    check(receiptsApi.verify(param, cluster))
  }, [param, cluster])

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const sig = input.trim().split('/').pop()?.split('?')[0] ?? ''
    if (sig) navigate(verifyPath(sig, cluster))
  }

  const onFile = async (f: File | undefined) => {
    if (!f) return
    try {
      const file = JSON.parse(await f.text()) as { signature?: string; cluster?: Cluster; summary?: unknown }
      const sig = file.signature || input.trim() || param
      if (!sig) return setErr('This file has no signature. Paste it above first.')
      setInput(sig)
      check(receiptsApi.verifyFile(sig, file.cluster === 'mainnet-beta' ? 'mainnet-beta' : cluster, file.summary ?? file))
    } catch {
      setErr('That file is not a Sidereon receipt.')
    } finally {
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  const verdict = res ? VERDICT[res.status] : null

  return (
    <div className="flex flex-col gap-8">
      <PageHeader eyebrow="Risk receipt" title="Check a receipt" sub="Anyone can check it. No account needed." />

      <form onSubmit={submit} className="flex flex-col gap-2.5 sm:flex-row">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Paste a transaction signature"
          spellCheck={false}
          aria-label="Transaction signature"
          className="h-11 min-w-0 flex-1 rounded-[8px] border border-[#2A2724] bg-[#121110] px-3.5 font-mono text-[13px] text-text-light outline-none placeholder:text-[#5E5B56] focus:border-gold/60"
        />
        <div className="flex gap-2">
          <button type="submit" className="btn btn-lg btn-accent flex-1 sm:flex-none" disabled={busy || !input.trim()}>
            {busy && <Orbit className="text-current" label="Checking" />}
            Check
          </button>
          <button type="button" className="btn btn-lg btn-secondary-dark" onClick={() => fileRef.current?.click()}>
            <FileArrowUpIcon className="size-4" />
            Receipt file
          </button>
          <input ref={fileRef} type="file" accept="application/json,.json" hidden onChange={(e) => void onFile(e.target.files?.[0])} />
        </div>
      </form>

      {err && <p className="m-enter text-[13.5px] text-down">{err}</p>}

      {busy && !res && (
        <Panel className="flex flex-col gap-4 p-6">
          <Shimmer className="h-20 w-20 rounded-full" />
          <Shimmer className="h-5 w-1/2" />
          <Shimmer className="h-4 w-1/3" />
        </Panel>
      )}

      {res && verdict && (
        <Panel className={cn('m-enter flex flex-col gap-7 p-6 sm:p-8', busy && 'opacity-60')}>
          <div className="flex flex-col gap-5 sm:flex-row sm:items-center">
            <Seal status={res.status} />
            <div className="flex flex-col gap-1.5">
              <h2 className="font-display text-[30px] leading-tight text-text-light">{verdict.title}</h2>
              <p className="text-[14px] text-text-dim">{verdict.sub}</p>
            </div>
          </div>

          {res.status !== 'not_found' && (
            <div className="grid grid-cols-1 gap-5 border-t border-[#262626] pt-6 sm:grid-cols-3">
              <Stat label={res.status === "not_a_receipt" ? "On-chain time" : "Stamped on Solana"} className="text-[20px]">
                {when(res.block_time)}
              </Stat>
              <Stat label="Signed by" className="font-mono text-[18px]">
                {res.signer ? shortAddress(res.signer, 6) : '—'}
              </Stat>
              <div className="flex flex-col gap-1.5">
                <Eyebrow>{res.cluster === 'devnet' ? 'Solana devnet' : 'Solana'}</Eyebrow>
                <a href={res.explorer_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[15px] text-gold-light hover:underline">
                  View on explorer <ArrowUpRightIcon className="size-3.5" />
                </a>
              </div>
            </div>
          )}

          {(res.summary || res.memo_fields) && (
            <div className="border-t border-[#262626] pt-6">
              <Snapshot v={res} />
            </div>
          )}

          {res.checks.length > 0 && (
            <ul className="flex flex-col gap-2 border-t border-[#262626] pt-6">
              {res.checks.map((c) => (
                <li key={c.label} className="flex items-center gap-2.5 text-[13.5px]">
                  <span className={cn('flex size-5 items-center justify-center rounded-full', c.ok ? 'bg-[#1E2A1D] text-up' : 'bg-[#2A1A16] text-down')}>
                    {c.ok ? <CheckIcon weight="bold" className="size-3" /> : <XIcon weight="bold" className="size-3" />}
                  </span>
                  <span className={c.ok ? 'text-text-light' : 'text-text-dim'}>{c.label}</span>
                </li>
              ))}
            </ul>
          )}

          {res.snapshot_hash && (
            <p className="truncate font-mono text-[10.5px] text-[#5E5B56]">SHA-256 {res.snapshot_hash}</p>
          )}
        </Panel>
      )}
    </div>
  )
}
