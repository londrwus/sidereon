// Solana helpers the UI needs before (or without) the wallet runtime: no web3.js import, so they stay in the app shell.

export function explorerTx(sig: string, cluster: 'devnet' | 'mainnet-beta' = 'devnet') {
  return `https://explorer.solana.com/tx/${sig}${cluster === 'devnet' ? '?cluster=devnet' : ''}`
}

export function explorerAddress(addr: string, cluster: 'devnet' | 'mainnet-beta' = 'mainnet-beta') {
  return `https://explorer.solana.com/address/${addr}${cluster === 'devnet' ? '?cluster=devnet' : ''}`
}

const B58 = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'

/** Same acceptance as `new PublicKey(s)`: valid base58 whose value fits in 32 bytes. */
export function isSolanaAddress(s: string) {
  if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(s)) return false
  const bytes: number[] = []
  for (const ch of s) {
    let carry = B58.indexOf(ch)
    for (let j = 0; j < bytes.length; j++) {
      carry += bytes[j] * 58
      bytes[j] = carry & 0xff
      carry >>= 8
    }
    while (carry) {
      bytes.push(carry & 0xff)
      carry >>= 8
    }
  }
  while (bytes.length && bytes[bytes.length - 1] === 0) bytes.pop()
  return bytes.length <= 32
}
