// Finishes a Phantom or Solflare deeplink round trip on the page the wallet redirected back to: adds the connected
// wallet as an account, records a stamped risk receipt or a placed hedge, turns alerts on after a signed message, or
// confirms a signed transaction, then restores the page.
import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { receiptsApi, verifyPath } from '@/lib/receipts'
import { solflareApi } from '@/lib/solflare'
import { explorerTx } from '@/lib/solana-lite'
import { DEEPLINK_WALLETS, consumeDeeplinkReturn, deeplinkAccount, hasDeeplinkReturn } from '@/lib/walletDeeplink'
import { requestWalletRuntime } from '@/lib/wallet'
import { refreshCoverage } from '../store/coverage'
import { usePortfolio } from '../store/portfolio'
import { useRisk } from '../store/risk'

let handled = false

export function useDeeplinkReturn() {
  const navigate = useNavigate()
  useEffect(() => {
    if (handled || !hasDeeplinkReturn()) return
    handled = true
    void consumeDeeplinkReturn().then(async (r) => {
      if (!r) return
      const name = DEEPLINK_WALLETS[r.wallet].name
      requestWalletRuntime()
      if (r.kind === 'error') {
        toast.error(r.message)
        return navigate(r.back, { replace: true })
      }
      if (r.kind === 'connect') {
        navigate(r.back, { replace: true })
        await usePortfolio.getState().connect({ provider: 'solana', address: r.publicKey, label: name })
        return
      }
      const ctx = r.ctx
      if (r.kind === 'message') {
        navigate(r.back, { replace: true })
        if (ctx?.kind !== 'alerts') return void toast.success(`Signed in ${name}`)
        try {
          await solflareApi.optIn(r.publicKey, r.message, r.signature)
          toast.success('Alerts go to this wallet now')
        } catch (e) {
          toast.error(e instanceof Error ? e.message : 'Could not turn alerts on.')
        }
        return
      }
      if (ctx?.kind === 'receipt') {
        void receiptsApi.attach(ctx.hash, r.signature).catch(() => undefined)
        useRisk.getState().addReceipt({ hash: ctx.hash, signature: r.signature, cluster: r.cluster, var95_usd: ctx.var95_usd, value_usd: ctx.value_usd, at: new Date().toISOString() })
        toast.success(`Risk receipt stamped on Solana ${r.cluster === 'devnet' ? 'devnet' : ''}`.trim())
        return navigate(verifyPath(r.signature, r.cluster), { replace: true })
      }
      navigate(r.back, { replace: true })
      const view = { label: 'View', onClick: () => window.open(explorerTx(r.signature, r.cluster), '_blank', 'noopener') }
      if (ctx?.kind === 'hedge') {
        const { kind: _, ...hedge } = ctx
        useRisk.getState().addHedge({ ...hedge, signature: r.signature, at: new Date().toISOString() })
        refreshCoverage(deeplinkAccount(r.wallet))
        return void toast.success(`Protection sent from ${name}`, { action: view })
      }
      toast.success(ctx?.kind === 'tx' ? `${ctx.label}: signed in ${name}` : `Signed in ${name}`, {
        action: view,
      })
    })
  }, [navigate])
}
