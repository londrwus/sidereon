// A wallet-adapter for phone browsers without an injected wallet: connects and signs through the Solflare app with
// deeplinks (lib/solflareDeeplink), so every existing signing flow (receipts, hedges) works unchanged up to the
// hand-off. The page unloads on the way to Solflare; the result is finished on the page Solflare returns to.
import {
  BaseWalletAdapter,
  WalletNotConnectedError,
  WalletReadyState,
  isVersionedTransaction,
  type SendTransactionOptions,
  type SupportedTransactionVersions,
  type TransactionOrVersionedTransaction,
  type WalletName,
} from '@solana/wallet-adapter-base'
import { PublicKey, type Connection, type TransactionSignature } from '@solana/web3.js'
import { connectViaSolflare, consumeSolflareReturn, deeplinkAccount, forgetDeeplink, signViaSolflare } from './solflareDeeplink'

const never = <T,>() => new Promise<T>(() => undefined)

export class SolflareDeeplinkAdapter extends BaseWalletAdapter<'Solflare'> {
  name = 'Solflare' as WalletName<'Solflare'>
  url = 'https://solflare.com'
  icon = '/assets/venues/solflare.webp'
  readonly supportedTransactionVersions: SupportedTransactionVersions = new Set(['legacy', 0] as const)
  private _publicKey: PublicKey | null = null
  private _connecting = false

  constructor() {
    super()
    void consumeSolflareReturn() // stores a fresh session before the provider's autoConnect asks for it
  }

  get publicKey() {
    return this._publicKey
  }
  get connecting() {
    return this._connecting
  }
  get readyState() {
    return WalletReadyState.Loadable
  }

  /** Page load: reconnect from a stored session only; never leave the page without a tap. */
  async autoConnect() {
    if (deeplinkAccount()) await this.connect()
  }

  async connect() {
    // already linked: say so again (the provider resets its state when its effects re-run)
    if (this._publicKey) return void this.emit('connect', this._publicKey)
    if (this._connecting) return
    const pk = deeplinkAccount()
    if (pk) {
      this._publicKey = new PublicKey(pk)
      this.emit('connect', this._publicKey)
      return
    }
    this._connecting = true
    connectViaSolflare()
    return never<void>()
  }

  async disconnect() {
    forgetDeeplink()
    this._publicKey = null
    this.emit('disconnect')
  }

  async sendTransaction<T extends TransactionOrVersionedTransaction<this['supportedTransactionVersions']>>(
    transaction: T,
    connection: Connection,
    _options?: SendTransactionOptions,
  ): Promise<TransactionSignature> {
    if (!this._publicKey) throw new WalletNotConnectedError()
    let bytes: Uint8Array
    if (isVersionedTransaction(transaction)) {
      bytes = transaction.serialize()
    } else {
      transaction.feePayer ??= this._publicKey
      if (!transaction.recentBlockhash) transaction.recentBlockhash = (await connection.getLatestBlockhash('confirmed')).blockhash
      bytes = transaction.serialize({ requireAllSignatures: false, verifySignatures: false })
    }
    signViaSolflare(bytes, connection.rpcEndpoint)
    return never<TransactionSignature>()
  }
}
