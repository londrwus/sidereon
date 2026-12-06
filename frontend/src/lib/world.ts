// World (world.xyz) orders: the wallet partially signs the unsigned order (World's Lander adds the last signature),
// then the backend forwards it to Lander, so World's API key never reaches the browser.
import { useEffect, useState } from 'react'
import type { Transaction, VersionedTransaction } from '@solana/web3.js'
import { api } from './api'
import type { WorldStatus } from './types'

let status: WorldStatus | null = null
let pending: Promise<WorldStatus> | null = null

/** Whether World is connected on the backend (null while loading). Fetched once per page load. */
export function useWorldStatus(): WorldStatus | null {
  const [s, setS] = useState(status)
  useEffect(() => {
    if (status) return
    let live = true
    ;(pending ??= api.worldStatus())
      .then((v) => {
        status = v
        if (live) setS(v)
      })
      .catch(() => {
        pending = null
      })
    return () => {
      live = false
    }
  }, [])
  return s
}

type Signer = (<T extends Transaction | VersionedTransaction>(tx: T) => Promise<T>) | undefined

function toBase64(bytes: Uint8Array): string {
  let s = ''
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(s)
}

/** Signs a World order in the user's wallet and submits it through Sidereon's Lander relay. Returns the signature. */
export async function signAndSubmitWorld(tx: Transaction | VersionedTransaction, signTransaction: Signer): Promise<string> {
  if (!signTransaction) throw new Error('This wallet cannot sign World orders. Try Phantom or Solflare.')
  const signed = await signTransaction(tx)
  // Lander's signature slot is still empty here: a legacy tx must not verify it on serialize
  const raw = 'version' in signed ? signed.serialize() : signed.serialize({ requireAllSignatures: false, verifySignatures: false })
  const { signature } = await api.worldSend(toBase64(raw))
  void import('./solana').then(({ mainnetConnection }) => mainnetConnection().confirmTransaction(signature, 'confirmed')).catch(() => undefined)
  return signature
}
