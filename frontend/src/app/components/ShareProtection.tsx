import { useEffect, useMemo, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { DeviceMobileIcon, InfoIcon, ShareNetworkIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { encode } from 'uqr'
import { api } from '@/lib/api'
import { usd } from '@/lib/format'
import type { ShareLinks } from '@/lib/types'
import { cn } from '@/lib/utils'

/** One SVG path for the whole code: cheap to render, crisp at any size. */
export function QrCode({ text, className, label = 'Solana Pay QR code' }: { text: string; className?: string; label?: string }) {
  const { d, size } = useMemo(() => {
    const qr = encode(text, { ecc: 'M', border: 2 })
    let path = ''
    qr.data.forEach((row, y) =>
      row.forEach((on, x) => {
        if (on) path += `M${x} ${y}h1v1h-1z`
      }),
    )
    return { d: path, size: qr.size }
  }, [text])
  return (
    <svg viewBox={`0 0 ${size} ${size}`} shapeRendering="crispEdges" className={className} role="img" aria-label={label}>
      <rect width={size} height={size} fill="#fff" />
      <path d={d} fill="#121110" />
    </svg>
  )
}

/** "Share as Blink" + "Sign on phone" for an outcome protection that Jupiter can fill. */
export function ShareProtection({ marketId, side, amountUsd, question }: { marketId: string; side: 'yes' | 'no'; amountUsd: number; question?: string }) {
  const [links, setLinks] = useState<ShareLinks | null>(null)
  const [qrOpen, setQrOpen] = useState(false)
  const amount = Math.max(5, Math.round(amountUsd))

  useEffect(() => {
    let live = true
    setLinks(null)
    api
      .shareLinks(marketId, side, amount)
      .then((l) => live && setLinks(l))
      .catch(() => live && setLinks(null))
    return () => {
      live = false
    }
  }, [marketId, side, amount])

  const copyBlink = async () => {
    if (!links) return
    try {
      await navigator.clipboard.writeText(links.blink_url)
      toast.success('Blink link copied', {
        description: links.public ? 'Paste it on X: anyone can protect in one tap.' : 'Opens once the site runs on a public https address.',
      })
    } catch {
      toast.error('Could not copy the link')
    }
  }

  return (
    <div className="rounded-[10px] border border-[#262626] bg-[#171717]">
      <div className="grid grid-cols-2 divide-x divide-[#262626]">
        <button type="button" disabled={!links} onClick={() => void copyBlink()} className="flex items-center justify-center gap-2 py-3 text-[13px] text-[#D8D4CC] transition-colors hover:text-text-light disabled:opacity-40">
          <ShareNetworkIcon className="size-4 text-gold" />
          Share as Blink
        </button>
        <button
          type="button"
          disabled={!links}
          aria-expanded={qrOpen}
          onClick={() => setQrOpen((o) => !o)}
          className={cn('flex items-center justify-center gap-2 py-3 text-[13px] transition-colors hover:text-text-light disabled:opacity-40', qrOpen ? 'text-text-light' : 'text-[#D8D4CC]')}
        >
          <DeviceMobileIcon className="size-4 text-gold" />
          Sign on phone
        </button>
      </div>
      <AnimatePresence initial={false}>
        {qrOpen && links && (
          <motion.div
            key="qr"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.22 }}
            className="overflow-hidden"
          >
            <div className="flex items-center gap-4 border-t border-[#262626] p-4">
              <a href={links.solana_pay_url} className="shrink-0 overflow-hidden rounded-[8px]" aria-label="Open in a Solana wallet">
                <QrCode text={links.solana_pay_url} className="size-[132px]" />
              </a>
              <div className="min-w-0 space-y-1.5">
                <p className="text-[15px] text-text-light">Scan with Phantom or Solflare</p>
                <p className="font-mono text-[10.5px] tracking-[0.06em] text-[#A9A49B] uppercase">
                  {usd(links.amount_usd)} of {links.side.toUpperCase()} · Solana Pay
                </p>
                {question && <p className="line-clamp-2 text-[12px] text-text-dim">{question}</p>}
                {!links.public && (
                  <p className="flex items-start gap-1.5 text-[11.5px] text-text-dim">
                    <InfoIcon className="mt-0.5 size-3.5 shrink-0 text-gold" />
                    Phones need the public https site
                  </p>
                )}
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
