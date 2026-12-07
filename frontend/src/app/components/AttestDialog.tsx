import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowUpRightIcon, DownloadSimpleIcon, DropIcon, LinkSimpleIcon, SealCheckIcon, StampIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { useWallet } from '@/lib/wallet'
import { LAMPORTS_PER_SOL } from '@solana/web3.js'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { api } from '@/lib/api'
import { shortAddress, usd } from '@/lib/format'
import { downloadReceipt, receiptsApi, verifyPath, verifyUrl, type Cluster, type ReceiptItem } from '@/lib/receipts'
import { buildMemoTx, devnetConnection, explorerTx, mainnetConnection, solBalance } from '@/lib/solana'
import { setDeeplinkContext } from '@/lib/walletDeeplink'
import type { Attestation } from '@/lib/types'
import { useRisk } from '../store/risk'
import { useUi } from '../store/ui'
import { useSignAndSend } from './HedgeTicket'
import { Eyebrow, Shimmer } from './kit'
import { useConnectWallet } from './WalletButton'
import { Orbit } from '../motion/Loader'
import { Reveal } from '../motion/Reveal'
import { SuccessBurst } from '../motion/SuccessBurst'

// The compass ornament settles in with the dialog: a short fade + 12 deg turn (transform / opacity only).
const COMPASS_CSS = `@keyframes sd-compass{from{opacity:0;transform:rotate(-12deg) scale(.94)}}
.sd-compass{animation:sd-compass 600ms var(--m-ease) 80ms backwards}
@media (prefers-reduced-motion:reduce){.sd-compass{animation:none}}`

export function AttestDialog() {
  const open = useUi((s) => s.attestOpen)
  const setOpen = useUi((s) => s.setAttest)
  const { publicKey, connected } = useWallet()
  const connectWallet = useConnectWallet()
  const signAndSend = useSignAndSend()
  const addReceipt = useRisk((s) => s.addReceipt)
  const [att, setAtt] = useState<Attestation | null>(null)
  const [balance, setBalance] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [airdropping, setAirdropping] = useState(false)
  const [sig, setSig] = useState<string | null>(null)
  const [history, setHistory] = useState<ReceiptItem[] | null>(null)
  const cluster: Cluster = att?.cluster ?? 'devnet'
  const mainnet = cluster === 'mainnet-beta'
  const net = mainnet ? 'Solana' : 'Solana devnet'
  const connection = () => (mainnet ? mainnetConnection() : devnetConnection())

  useEffect(() => {
    if (!open || !publicKey) return setHistory(null)
    let live = true
    receiptsApi
      .history(publicKey.toBase58(), cluster)
      .then((h) => live && setHistory(h))
      .catch(() => live && setHistory(null))
    return () => {
      live = false
    }
  }, [open, publicKey, sig, cluster])

  const copyLink = async (s: string) => {
    try {
      await navigator.clipboard.writeText(verifyUrl(s, cluster))
      toast.success('Check link copied')
    } catch {
      toast.error('Could not copy the link.')
    }
  }

  useEffect(() => {
    if (!open) return
    setSig(null)
    setAtt(null)
    api
      .attest(publicKey?.toBase58())
      .then(setAtt)
      .catch((e: unknown) => toast.error(e instanceof Error ? e.message : 'Could not build the receipt.'))
  }, [open, publicKey])

  useEffect(() => {
    if (!open || !publicKey || !att) return setBalance(null)
    let live = true // the cluster is known only once the attestation is in; a late answer must not overwrite a newer one
    solBalance(mainnet ? mainnetConnection() : devnetConnection(), publicKey)
      .then((b) => live && setBalance(b))
      .catch(() => live && setBalance(null))
    return () => {
      live = false
    }
  }, [open, publicKey, sig, mainnet, att])

  const airdrop = async () => {
    if (!publicKey) return
    setAirdropping(true)
    try {
      const conn = devnetConnection()
      const s = await conn.requestAirdrop(publicKey, LAMPORTS_PER_SOL)
      await conn.confirmTransaction(s, 'confirmed')
      setBalance(await solBalance(conn, publicKey))
      toast.success('1 devnet SOL received')
    } catch {
      toast.error('The public devnet faucet is rate-limited right now.', {
        description: 'Use faucet.solana.com with your address, then try again.',
        action: { label: 'Open faucet', onClick: () => window.open('https://faucet.solana.com', '_blank', 'noopener') },
      })
    } finally {
      setAirdropping(false)
    }
  }

  const stamp = async () => {
    if (!att) return
    if (!connected || !publicKey) return connectWallet()
    setBusy(true)
    try {
      const conn = connection()
      const tx = await buildMemoTx(conn, publicKey, att.memo)
      const sum = att.summary as { total_value_usd?: number; var95_usd?: number }
      // a phone signing in the Phantom or Solflare app finishes this on the page the wallet returns to (useDeeplinkReturn)
      setDeeplinkContext({ kind: 'receipt', hash: att.snapshot_hash, var95_usd: sum?.var95_usd ?? null, value_usd: sum?.total_value_usd ?? null, cluster })
      const s = await signAndSend(tx, conn)
      setSig(s)
      void receiptsApi.attach(att.snapshot_hash, s).catch(() => undefined)
      addReceipt({ hash: att.snapshot_hash, signature: s, cluster, var95_usd: sum?.var95_usd ?? null, value_usd: sum?.total_value_usd ?? null, at: new Date().toISOString() })
      toast.success(`Risk receipt stamped on ${net}`)
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Could not send the transaction.'
      toast.error(/reject|cancel|denied/i.test(msg) ? 'You cancelled the signature.' : /insufficient|debit|0x1|no record of a prior credit/i.test(msg) ? mainnet ? 'Your wallet needs a little SOL for the fee.' : 'Your devnet wallet needs a little SOL for the fee.' : msg)
    } finally {
      setDeeplinkContext(null)
      setBusy(false)
    }
  }

  const summary = att?.summary as { total_value_usd?: number; var95_usd?: number; top_events?: unknown[] } | undefined

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="max-w-[520px] gap-0 overflow-hidden rounded-[14px] border-[#2A2724] bg-[#141312] p-0 sm:max-w-[520px]">
        <img src="/assets/objects/compass.webp" alt="" aria-hidden width={128} height={128} decoding="async" className="sd-compass pointer-events-none absolute -top-6 -right-6 h-32 w-auto opacity-90 drop-shadow-[0_16px_30px_rgba(0,0,0,0.6)]" />
        <style href="sd-attest-motion" precedence="default">
          {COMPASS_CSS}
        </style>
        <div className="relative space-y-2 px-6 pt-6 pb-4 pr-28">
          <div className="flex items-center gap-2 text-gold-light">
            <StampIcon className="size-4" />
            <Eyebrow gold>Risk receipt · {net}</Eyebrow>
          </div>
          <DialogTitle className="font-display text-[28px] leading-tight font-normal text-text-light">Stamp today’s risk on-chain</DialogTitle>
          <DialogDescription className="text-[13.5px] text-text-dim">
            A fingerprint of today’s risk, timestamped on Solana. Your holdings stay private.
          </DialogDescription>
        </div>
        <div className="space-y-4 px-6 pb-6">
          <Reveal
            ready={!!att}
            className="rounded-[10px] border border-[#262626] bg-[#0E0D0C] p-4 font-mono text-[11.5px]"
            skeleton={
              <div className="space-y-2">
                <Shimmer className="h-4" />
                <Shimmer className="h-4 w-2/3" />
                <Shimmer className="h-4 w-1/2" />
              </div>
            }
          >
            {att && (
              <div className="space-y-2.5">
                <div className="flex justify-between gap-3">
                  <span className="text-text-dim">SHA-256</span>
                  <span className="truncate text-gold-light">{shortAddress(att.snapshot_hash, 12)}</span>
                </div>
                {summary?.total_value_usd != null && (
                  <div className="flex justify-between">
                    <span className="text-text-dim">VALUE</span>
                    <span className="text-text-light">${Math.round(summary.total_value_usd).toLocaleString()}</span>
                  </div>
                )}
                {summary?.var95_usd != null && (
                  <div className="flex justify-between">
                    <span className="text-text-dim">BAD CASE · 90D</span>
                    <span className="text-down">−${Math.round(summary.var95_usd).toLocaleString()}</span>
                  </div>
                )}
                <div className="border-t border-[#262626] pt-2.5 break-all text-[#8C8880]">memo: {att.memo}</div>
              </div>
            )}
          </Reveal>

          {connected && !mainnet && balance !== null && balance < 0.001 && !sig && (
            <div className="m-enter flex items-center gap-3 rounded-[10px] border border-[#4A3A22] bg-[#1C1915] p-3.5 text-[13px] text-[#D8D4CC]">
              <DropIcon className="size-4 shrink-0 text-gold" />
              <span className="flex-1">Your wallet has 0 devnet SOL. The fee is a fraction of a cent, but you need a little test SOL.</span>
              <button onClick={() => void airdrop()} disabled={airdropping} className="btn btn-sm btn-secondary-dark shrink-0">
                {airdropping && <Orbit className="text-current" label="Requesting devnet SOL" />}
                {airdropping ? 'Requesting…' : 'Get 1 SOL'}
              </button>
            </div>
          )}

          {sig ? (
            <div className="m-fade-in rounded-[10px] border border-[#3E5A3B] bg-[#151B14] p-5">
              <SuccessBurst
                size={52}
                title={`Stamped on ${net}`}
                detail={
                  <a href={explorerTx(sig, cluster)} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono text-xs text-gold-light hover:underline">
                    View on explorer · {shortAddress(sig, 8)} <ArrowUpRightIcon className="size-3" />
                  </a>
                }
              />
              <div className="mt-4 grid grid-cols-3 gap-2">
                <button className="btn btn-sm btn-secondary-dark" onClick={() => att && downloadReceipt(att, sig)}>
                  <DownloadSimpleIcon className="size-3.5" />
                  Receipt
                </button>
                <button className="btn btn-sm btn-secondary-dark" onClick={() => void copyLink(sig)}>
                  <LinkSimpleIcon className="size-3.5" />
                  Copy link
                </button>
                <Link to={verifyPath(sig, cluster)} onClick={() => setOpen(false)} className="btn btn-sm btn-secondary-dark">
                  <SealCheckIcon className="size-3.5" />
                  Check it
                </Link>
              </div>
            </div>
          ) : (
            <div className="flex gap-2">
              <button className="btn btn-lg btn-accent flex-1" disabled={!att || busy} onClick={() => void stamp()}>
                {busy && <Orbit className="text-current" label="Signing" />}
                {connected ? (mainnet ? 'Sign & stamp' : 'Sign & stamp on devnet') : 'Connect wallet to stamp'}
              </button>
              <button className="btn btn-lg btn-secondary-dark" onClick={() => setOpen(false)}>
                Close
              </button>
            </div>
          )}
          {history && history.length > 0 && (
            <div className="space-y-1.5 border-t border-[#262626] pt-4">
              <Eyebrow>Your receipts on Solana</Eyebrow>
              <ul className="space-y-1">
                {history.slice(0, 4).map((r) => (
                  <li key={r.signature}>
                    <Link
                      to={verifyPath(r.signature, r.cluster)}
                      onClick={() => setOpen(false)}
                      className="flex items-center gap-3 rounded-[8px] px-2 py-1.5 font-mono text-[11.5px] transition-colors hover:bg-white/[0.04]"
                    >
                      <span className="size-1.5 shrink-0 rounded-full bg-gold" />
                      <span className="flex-1 text-text-dim">
                        {r.block_time ? new Date(r.block_time).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : 'Pending'}
                      </span>
                      {r.memo_fields.var95 != null && <span className="text-down">−{usd(r.memo_fields.var95)}</span>}
                      <ArrowUpRightIcon className="size-3 text-text-muted" />
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {connected && balance !== null && <p className="text-center font-mono text-[10.5px] text-[#5E5B56]">{mainnet ? 'BALANCE' : 'DEVNET BALANCE'} {balance.toFixed(3)} SOL</p>}
        </div>
      </DialogContent>
    </Dialog>
  )
}
