// A wallet-adapter for phone browsers without an injected wallet: connects and signs through the Phantom or Solflare
// app with deeplinks (lib/walletDeeplink), so every existing signing flow (receipts, hedges) works unchanged up to the
// hand-off. The page unloads on the way to the wallet; the result is finished on the page the wallet returns to.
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
import {
  DEEPLINK_WALLETS,
  connectViaDeeplink,
  consumeDeeplinkReturn,
  deeplinkAccount,
  forgetDeeplink,
  signMessageViaDeeplink,
  signViaDeeplink,
  type DeeplinkWallet,
} from './walletDeeplink'

const never = <T,>() => new Promise<T>(() => undefined)

const SITE: Record<DeeplinkWallet, string> = { phantom: 'https://phantom.com', solflare: 'https://solflare.com' }

class DeeplinkWalletAdapter extends BaseWalletAdapter {
  name: WalletName
  url: string
  icon: string
  readonly supportedTransactionVersions: SupportedTransactionVersions = new Set(['legacy', 0] as const)
  private readonly wallet: DeeplinkWallet
  private _publicKey: PublicKey | null = null
  private _connecting = false

  constructor(wallet: DeeplinkWallet) {
    super()
    this.wallet = wallet
    this.name = DEEPLINK_WALLETS[wallet].name as WalletName
    this.url = SITE[wallet]
    this.icon = `/assets/venues/${wallet}.webp`
    void consumeDeeplinkReturn() // stores a fresh session before the provider's autoConnect asks for it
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
    if (deeplinkAccount(this.wallet)) await this.connect()
  }

  async connect() {
    // already linked: say so again (the provider resets its state when its effects re-run)
    if (this._publicKey) return void this.emit('connect', this._publicKey)
    if (this._connecting) return
    const pk = deeplinkAccount(this.wallet)
    if (pk) {
      this._publicKey = new PublicKey(pk)
      this.emit('connect', this._publicKey)
      return
    }
    this._connecting = true
    connectViaDeeplink(this.wallet)
    return never<void>()
  }

  /** Local only: the provider also calls this when switching wallets. The wallet-side disconnect is an explicit tap. */
  async disconnect() {
    forgetDeeplink(this.wallet)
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
    signViaDeeplink(this.wallet, bytes, connection.rpcEndpoint)
    return never<TransactionSignature>()
  }

  async signMessage(message: Uint8Array): Promise<Uint8Array> {
    if (!this._publicKey) throw new WalletNotConnectedError()
    signMessageViaDeeplink(this.wallet, message)
    return never<Uint8Array>()
  }
}

export class PhantomDeeplinkAdapter extends DeeplinkWalletAdapter {
  constructor() {
    super('phantom')
  }
}

export class SolflareDeeplinkAdapter extends DeeplinkWalletAdapter {
  constructor() {
    super('solflare')
  }
}
