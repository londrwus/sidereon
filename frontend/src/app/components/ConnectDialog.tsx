import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { ArrowUpRightIcon, CaretDownIcon, EyeIcon, EyeSlashIcon, WarningCircleIcon, XIcon } from '@phosphor-icons/react'
import type { WalletName } from '@solana/wallet-adapter-base'
import { toast } from 'sonner'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import type { Account, ConnectorField, ConnectorSpec } from '@/lib/types'
import { requestWalletRuntime, useWallet, whenWalletReady } from '@/lib/wallet'
import { cn } from '@/lib/utils'
import { usePortfolio } from '../store/portfolio'
import { useUi } from '../store/ui'
import { DUR, EASE, Orbit, SuccessBurst } from '../motion'
import { ConnectorLogo, FreeBadge, KINDS, connectAccount } from './connectorMeta'
import { SegIndicator, useSegGroup } from './RiskKit'

/** How long the "connected" moment shows before the dialog closes (ms) */
const SUCCESS_MS = 1400

const input =
  'w-full rounded-lg border border-[#2A2724] bg-[#121110] px-3 text-[13.5px] text-text-light outline-none transition-colors placeholder:text-[#5E5B56] focus:border-[#5A4128]'

/** Keeps password managers and autofill away from API keys. */
const noFill = { autoComplete: 'off', spellCheck: false, 'data-1p-ignore': true, 'data-lpignore': 'true', 'data-form-type': 'other' } as const

const OPTION_LABEL: Record<string, string> = { auto: 'Auto', live: 'Live', demo: 'Practice', paper: 'Paper', sandbox: 'Sandbox', real: 'Real' }

function initial(spec: ConnectorSpec) {
  const v: Record<string, string> = {}
  for (const f of spec.fields) if (f.type === 'select') v[f.name] = f.default ?? f.options?.[0] ?? ''
  return v
}

function Field({ f, value, onChange, autoFocus }: { f: ConnectorField; value: string; onChange: (v: string) => void; autoFocus?: boolean }) {
  const [reveal, setReveal] = useState(false)
  const seg = useSegGroup()
  const id = `cf-${f.name}`
  const masked = f.secret && !reveal
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="flex items-baseline justify-between gap-2 text-[12.5px] text-[#CFC9BF]">
        <span>{f.label}</span>
        {!f.required && f.type !== 'select' && <span className="text-[11px] text-[#6B6862]">optional</span>}
      </label>
      {f.type === 'select' ? (
        <div id={id} role="radiogroup" aria-label={f.label} className="isolate flex rounded-lg border border-[#2A2724] bg-[#121110] p-[3px]">
          {(f.options ?? []).map((o) => (
            <button
              key={o}
              type="button"
              role="radio"
              aria-checked={value === o}
              onClick={() => onChange(o)}
              className={cn('relative h-8 flex-1 rounded-md px-3 text-[12.5px] transition-colors', value === o ? 'text-text-light' : 'text-text-dim hover:text-text-light')}
            >
              {value === o && <SegIndicator group={seg} radius={6} className="shadow-none" />}
              {OPTION_LABEL[o] ?? o}
            </button>
          ))}
        </div>
      ) : (
        <div className="relative">
          {f.type === 'textarea' ? (
            <textarea
              id={id}
              rows={f.secret ? 4 : 3}
              value={value}
              onChange={(e) => onChange(e.target.value)}
              placeholder={f.placeholder}
              autoFocus={autoFocus}
              className={cn(input, 'min-h-[76px] resize-none py-2.5 font-mono text-[12px] leading-relaxed', f.secret && 'pr-10')}
              style={masked ? ({ WebkitTextSecurity: 'disc' } as CSSProperties) : undefined}
              {...noFill}
            />
          ) : (
            <input
              id={id}
              type={masked ? 'password' : 'text'}
              value={value}
              onChange={(e) => onChange(e.target.value)}
              placeholder={f.placeholder ?? (f.secret ? '••••••••••••' : undefined)}
              autoFocus={autoFocus}
              className={cn(input, 'h-10', f.secret && 'pr-10 font-mono text-[12.5px]')}
              {...noFill}
            />
          )}
          {f.secret && (
            <button
              type="button"
              onClick={() => setReveal((r) => !r)}
              className="absolute top-2 right-2 grid size-6 place-items-center rounded-md text-[#6B6862] transition-colors hover:text-text-light"
              aria-label={reveal ? `Hide ${f.label}` : `Show ${f.label}`}
            >
              {reveal ? <EyeSlashIcon className="size-4" /> : <EyeIcon className="size-4" />}
            </button>
          )}
        </div>
      )}
      {f.help && <p className="text-[11.5px] leading-snug text-[#6B6862]">{f.help}</p>}
    </div>
  )
}

function HowTo({ spec }: { spec: ConnectorSpec }) {
  const [open, setOpen] = useState(false)
  const lines = spec.instructions.split('\n').map((l) => l.trim()).filter(Boolean)
  const steps = lines.filter((l) => /^\d+\./.test(l)).map((l) => l.replace(/^\d+\.\s*/, ''))
  const prose = lines.filter((l) => !/^\d+\./.test(l))
  return (
    <div className="rounded-[10px] border border-[#2A2724] bg-[#121110]">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left text-[12.5px] text-gold-light">
        {spec.kind === 'wallet' ? 'Where to find it' : 'How to get this key'}
        <CaretDownIcon className={cn('size-3.5 transition-transform duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)]', open && 'rotate-180')} />
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0, transition: { duration: DUR.ui, ease: EASE } }} exit={{ opacity: 0, transition: { duration: DUR.fast } }}>
            <div className="flex flex-col gap-2.5 border-t border-[#211F1D] px-3.5 pt-3 pb-3.5 text-[12.5px] leading-relaxed text-[#A9A49B]">
              {prose.slice(0, steps.length ? 1 : prose.length).map((p) => (
                <p key={p}>{p}</p>
              ))}
              {steps.length > 0 && (
                <ol className="flex flex-col gap-1.5">
                  {steps.map((s, i) => (
                    <li key={s} className="flex gap-2.5">
                      <span className="mt-[3px] grid size-4 shrink-0 place-items-center rounded-full bg-[#232120] font-mono text-[9.5px] text-gold-light">{i + 1}</span>
                      <span>{s}</span>
                    </li>
                  ))}
                </ol>
              )}
              {steps.length > 0 && prose.slice(1).map((p) => <p key={p}>{p}</p>)}
              {spec.docs_url && (
                <a href={spec.docs_url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 self-start text-gold-light hover:underline">
                  Official guide <ArrowUpRightIcon className="size-3" />
                </a>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ Solana wallets

// Phantom first; Phantom and Solflare also connect on phones through their apps (deeplinks), Solflare on desktop
// through its web wallet or MetaMask Snap too.
const WALLETS = ['Phantom', 'Solflare', 'Backpack'] as const

/** Connect a Solana wallet extension (wallet-adapter), then add its public key as a read-only account. */
function useWalletLink(onDone: (a: Account) => void) {
  const { wallet, connect: connectAdapter, connected, connecting, publicKey } = useWallet()
  const connect = usePortfolio((s) => s.connect)
  const setNoWallet = useUi((s) => s.setNoWallet)
  const [pending, setPending] = useState<string | null>(null)

  useEffect(() => {
    if (!pending || wallet?.adapter.name !== pending) return
    if (connected && publicKey) {
      const name = pending
      setPending(null)
      void connect({ provider: 'solana', address: publicKey.toBase58(), label: name }).then((a) => a && onDone(a))
    } else if (!connecting) {
      connectAdapter().catch(() => {
        setPending(null)
        toast.error(`${pending} did not connect. Approve the request in the extension and try again.`)
      })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pending, wallet, connected, publicKey])

  const start = async (name: string) => {
    const { wallet: live } = await whenWalletReady()
    const w = live.wallets.find((x) => x.adapter.name === name)
    const state: string | undefined = w?.readyState
    if (state !== 'Installed' && state !== 'Loadable') return setNoWallet(true)
    if (live.connected && live.publicKey && live.wallet?.adapter.name === name) {
      void connect({ provider: 'solana', address: live.publicKey.toBase58(), label: name }).then((a) => a && onDone(a))
      return
    }
    setPending(name)
    live.select(name as WalletName)
  }
  return { start, pending }
}

function SolanaWallets({ onDone }: { onDone: (a: Account) => void }) {
  const link = useWalletLink(onDone)
  useEffect(requestWalletRuntime, [])
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-3 gap-2">
        {WALLETS.map((w) => (
          <button
            key={w}
            type="button"
            onClick={() => void link.start(w)}
            disabled={!!link.pending}
            className={cn(
              'm-press m-tint flex h-11 items-center justify-center gap-2 rounded-lg border bg-[#1A1917] text-[13px] text-text-light hover:bg-[#1F1D1B] disabled:opacity-60',
              w === 'Backpack' ? 'border-[#2A2724]' : 'border-[#5A4128]',
            )}
          >
            {link.pending === w ? <Orbit size={16} label={`Connecting ${w}`} /> : <ConnectorLogo id={w.toLowerCase()} size={20} className="rounded-[6px]" />}
            {w}
          </button>
        ))}
      </div>
      <div className="flex items-center gap-3 text-[11px] text-[#6B6862]">
        <span className="h-px flex-1 bg-[#2A2724]" />
        or paste addresses
        <span className="h-px flex-1 bg-[#2A2724]" />
      </div>
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ dialog

function ConnectForm({ spec, onClose, onConnected }: { spec: ConnectorSpec; onClose: () => void; onConnected?: (a: Account) => void }) {
  const [values, setValues] = useState<Record<string, string>>(() => initial(spec))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [linked, setLinked] = useState<Account | null>(null)
  const ready = spec.fields.every((f) => !f.required || (values[f.name] ?? '').trim())
  const kind = KINDS.find((k) => k.key === spec.kind)?.label.replace(/s$/, '')

  // Success moment: the check draws and the ring expands once, then the dialog closes on its own.
  const done = (a: Account) => {
    setValues(initial(spec))
    onConnected?.(a)
    setLinked(a)
  }
  const closeRef = useRef(onClose)
  useEffect(() => {
    closeRef.current = onClose
  })
  useEffect(() => {
    if (!linked) return
    const t = setTimeout(() => closeRef.current(), SUCCESS_MS)
    return () => clearTimeout(t)
  }, [linked])

  if (linked) {
    const n = linked.holdings_count ?? 0
    return (
      <div className="flex flex-col items-center gap-2 px-6 pt-10 pb-9">
        <DialogTitle className="sr-only">{spec.label} connected</DialogTitle>
        <DialogDescription className="sr-only">Your account is linked read-only.</DialogDescription>
        <SuccessBurst title={`${spec.label} connected`} detail={n ? `${n} holding${n === 1 ? '' : 's'} · read-only` : 'Read-only · nothing moves without your signature'} />
        <button type="button" onClick={onClose} className="btn btn-sm btn-secondary m-burst-text mt-4" style={{ animationDelay: '600ms' }}>
          Done
        </button>
      </div>
    )
  }

  const submit = async () => {
    if (!ready || busy) return
    const credentials: Record<string, string> = {}
    for (const f of spec.fields) {
      const v = (values[f.name] ?? '').trim()
      if (v) credentials[f.name] = v
    }
    setBusy(true)
    setError(null)
    const res = await connectAccount(spec.key, credentials)
    setBusy(false)
    // credentials never outlive the request in component state; addresses and options stay for a retry
    setValues((v) => {
      const next = { ...v }
      for (const f of spec.fields) if (f.secret) next[f.name] = ''
      return next
    })
    if (res.account) done(res.account)
    else setError(res.error ?? 'Something went wrong.')
  }

  return (
    <form
      className="flex flex-col"
      onSubmit={(e) => {
        e.preventDefault()
        void submit()
      }}
    >
      <div className="flex items-start gap-3.5 px-5 pt-5 sm:px-6 sm:pt-6">
        <ConnectorLogo id={spec.key} label={spec.label} size={44} />
        <div className="min-w-0 flex-1 pt-0.5">
          <DialogTitle className="font-display text-[24px] leading-none font-normal text-text-light">{spec.label}</DialogTitle>
          <DialogDescription asChild>
            <div className="mt-2 flex items-center gap-2.5">
              <span className="eyebrow text-[9.5px] text-text-dim">{kind}</span>
              <FreeBadge />
            </div>
          </DialogDescription>
        </div>
        <button type="button" onClick={onClose} className="grid size-8 shrink-0 place-items-center rounded-[8px] text-text-dim transition-colors hover:bg-white/5 hover:text-text-light" aria-label="Close">
          <XIcon className="size-4" />
        </button>
      </div>

      <div className="flex flex-col gap-4 px-5 py-5 sm:px-6">
        {spec.key === 'solana' && <SolanaWallets onDone={done} />}
        {spec.fields.map((f, i) => (
          <Field
            key={f.name}
            f={f}
            value={values[f.name] ?? ''}
            autoFocus={i === 0 && spec.key !== 'solana'}
            onChange={(v) => {
              setValues((s) => ({ ...s, [f.name]: v }))
              if (error) setError(null)
            }}
          />
        ))}
        <HowTo spec={spec} />
        <AnimatePresence initial={false}>
          {error && (
            <motion.div
              initial={{ opacity: 0, y: -4 }}
              animate={{ opacity: 1, y: 0, transition: { duration: DUR.ui, ease: EASE } }}
              exit={{ opacity: 0, transition: { duration: DUR.fast } }}
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-[#4A2418] bg-[#211410] px-3 py-2.5 text-[12.5px] leading-snug text-[#E9A58F]"
            >
              <WarningCircleIcon weight="fill" className="mt-px size-4 shrink-0 text-down" />
              <span>{error}</span>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      <div className="flex items-center gap-2 border-t border-[#211F1D] px-5 py-4 sm:px-6">
        <span className="mr-auto hidden text-[11.5px] text-[#6B6862] sm:block">{spec.kind === 'wallet' ? 'Public data only' : 'Encrypted, never shown again'}</span>
        <button type="button" onClick={onClose} className="btn btn-md btn-secondary flex-1 sm:flex-none">
          Cancel
        </button>
        <button type="submit" disabled={!ready || busy} className="btn btn-md btn-accent flex-1 sm:flex-none">
          {busy && <Orbit label="Connecting" className="text-current" />}
          {busy ? 'Connecting…' : 'Connect'}
        </button>
      </div>
    </form>
  )
}

/** Connect dialog generated from a catalog entry: fields, secret masking, how-to, inline backend errors. */
export function ConnectDialog({ spec, onClose, onConnected }: { spec: ConnectorSpec | null; onClose: () => void; onConnected?: (a: Account) => void }) {
  // Keep the last spec on screen while the dialog plays its close animation (no empty shell); every opening gets a
  // fresh form (the key counts openings).
  const [last, setLast] = useState<{ spec: ConnectorSpec; n: number } | null>(null)
  if (spec && spec !== last?.spec) setLast({ spec, n: (last?.n ?? 0) + 1 })
  const shown = spec ?? last?.spec ?? null
  return (
    <Dialog open={!!spec} onOpenChange={(o) => !o && onClose()}>
      <DialogContent showCloseButton={false} className="m-pop max-h-[calc(100dvh-2rem)] gap-0 overflow-y-auto border border-[#2A2724] bg-[#161514] p-0 ring-0 sm:max-w-[460px]">
        {shown && <ConnectForm key={`${shown.key}-${last?.n ?? 0}`} spec={shown} onClose={onClose} onConnected={onConnected} />}
      </DialogContent>
    </Dialog>
  )
}
