import type { Holding } from '@/lib/types'

/** A stock or ETF held as a token in a Solana wallet (an xStock such as NVDAx). */
export function isSolanaStock(h: Pick<Holding, 'source' | 'asset_class'>) {
  return h.source === 'solana' && (h.asset_class === 'equity' || h.asset_class === 'etf')
}

/** Tiny "on Solana" tag next to a tokenized stock's symbol. */
export function OnSolanaChip() {
  return (
    <span
      title="Tokenized share in your Solana wallet (xStock)"
      className="ml-1.5 inline-flex translate-y-[-1px] items-center gap-1 rounded-full border border-white/10 bg-black/40 py-px pr-1.5 pl-1 align-middle font-mono text-[9px] font-normal tracking-[0.06em] text-[#A9A49B] uppercase"
    >
      <svg viewBox="0 0 397.7 311.7" className="h-[7px] w-auto" aria-hidden>
        <defs>
          <linearGradient id="sol-chip" gradientUnits="userSpaceOnUse" x1="0" y1="311.7" x2="397.7" y2="0">
            <stop offset="0" stopColor="#9945FF" />
            <stop offset="1" stopColor="#14F195" />
          </linearGradient>
        </defs>
        <g fill="url(#sol-chip)">
          <path d="M64.6 237.9c2.4-2.4 5.7-3.8 9.2-3.8h317.4c5.8 0 8.7 7 4.6 11.1l-62.7 62.7c-2.4 2.4-5.7 3.8-9.2 3.8H6.5c-5.8 0-8.7-7-4.6-11.1l62.7-62.7z" />
          <path d="M64.6 3.8C67.1 1.4 70.4 0 73.8 0h317.4c5.8 0 8.7 7 4.6 11.1l-62.7 62.7c-2.4 2.4-5.7 3.8-9.2 3.8H6.5c-5.8 0-8.7-7-4.6-11.1L64.6 3.8z" />
          <path d="M333.1 120.1c-2.4-2.4-5.7-3.8-9.2-3.8H6.5c-5.8 0-8.7 7-4.6 11.1l62.7 62.7c2.4 2.4 5.7 3.8 9.2 3.8h317.4c5.8 0 8.7-7 4.6-11.1l-62.7-62.7z" />
        </g>
      </svg>
      on Solana
    </span>
  )
}
