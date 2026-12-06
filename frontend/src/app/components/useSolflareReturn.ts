// Finishes a Solflare deeplink round trip on the page Solflare redirected back to: adds the connected wallet as an
// account, records a stamped risk receipt, or confirms a signed transaction, then restores the page the user left.
import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { receiptsApi, verifyPath } from '@/lib/receipts'
import { explorerTx } from '@/lib/solana-lite'
import { consumeSolflareReturn, hasSolflareReturn } from '@/lib/solflareDeeplink'
import { requestWalletRuntime } from '@/lib/wallet'
import { usePortfolio } from '../store/portfolio'
import { useRisk } from '../store/risk'

let handled = false

export function useSolflareReturn() {
  const navigate = useNavigate()
  useEffect(() => {
    if (handled || !hasSolflareReturn()) return
    handled = true
    void consumeSolflareReturn().then(async (r) => {
      if (!r) return
      requestWalletRuntime()
      if (r.kind === 'error') {
        toast.error(r.message)
        return navigate(r.back, { replace: true })
      }
      if (r.kind === 'connect') {
        navigate(r.back, { replace: true })
        await usePortfolio.getState().connect({ provider: 'solana', address: r.publicKey, label: 'Solflare' })
        return
      }
      const ctx = r.ctx
      if (ctx?.kind === 'receipt') {
        void receiptsApi.attach(ctx.hash, r.signature).catch(() => undefined)
        useRisk.getState().addReceipt({ hash: ctx.hash, signature: r.signature, cluster: r.cluster, var95_usd: ctx.var95_usd, value_usd: ctx.value_usd, at: new Date().toISOString() })
        toast.success(`Risk receipt stamped on Solana ${r.cluster === 'devnet' ? 'devnet' : ''}`.trim())
        return navigate(verifyPath(r.signature, r.cluster), { replace: true })
      }
      navigate(r.back, { replace: true })
      toast.success(ctx?.kind === 'tx' ? `${ctx.label}: signed in Solflare` : 'Signed in Solflare', {
        action: { label: 'View', onClick: () => window.open(explorerTx(r.signature, r.cluster), '_blank', 'noopener') },
      })
    })
  }, [navigate])
}
