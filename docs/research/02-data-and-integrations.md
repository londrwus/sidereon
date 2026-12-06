# 02 — Data sources & integrations (Sidereon)

Researched 2026-12-04 (UTC). Hackathon: Solana "Perps and Prediction Markets", submissions close **Tue Dec 8 2026, 4:00 pm ET**.

**Labels used below**
- **[V-live]**: we called the endpoint ourselves on 2026-12-04 and saw this response or field.
- **[V-docs]**: taken from the provider's official docs or spec, but not called.
- **[I]**: inferred from third-party articles, search results or memory. Re-check before relying on it.

**CORS matrix [V-live]** (sent `Origin: http://localhost:5173`). This decides what the Vite frontend may call directly and what needs the FastAPI proxy.

| API | Browser-callable? |
|---|---|
| Polymarket Gamma / CLOB / Data API | yes (`Access-Control-Allow-Origin: *`) |
| Jupiter `api.jup.ag` (prediction, price, tokens) | yes (reflects origin) |
| Phoenix `perp-api.phoenix.trade` | yes (`*`) |
| CoinGecko `api.coingecko.com` | yes (`*`) |
| Pyth Hermes (metadata) | yes |
| **Kalshi** `api.elections.kalshi.com` | **no: returns 403 when an `Origin` header is present.** Proxy via backend |
| **Solana public RPC** `api.mainnet-beta.solana.com` | **no: 403 with Origin.** Use Helius or a backend proxy |
| **Yahoo Finance** chart | **no** CORS headers. Backend only |

Rule of thumb: **all market data goes through FastAPI + Redis** anyway (rate limits, normalisation, caching). Only wallet signing happens in the browser.

---

## 1. Polymarket (keyless, read-only)

Base URLs:
- Gamma (discovery/metadata): `https://gamma-api.polymarket.com`
- CLOB (prices, books, history): `https://clob.polymarket.com`
- Data API (wallet positions, trades): `https://data-api.polymarket.com/v2`

All read endpoints below work **without auth** [V-live]. Trading (posting orders) needs L1/L2 CLOB auth on Polygon. Not needed for us: hedges are executed on Solana, see section 3.

### 1.1 Gamma API

| Purpose | Request |
|---|---|
| Top open markets | `GET /markets?active=true&closed=false&order=volume24hr&ascending=false&limit=50` [V-live] |
| Keyset pagination (new, documented) | `GET /markets/keyset?closed=false&limit=100&after_cursor=…` → `{markets:[…], next_cursor}` [V-live] |
| Market by slug / id | `GET /markets/slug/{slug}`, `GET /markets/{id}` [V-docs] |
| Events (groups of markets) | `GET /events?active=true&closed=false&limit=50` ; `GET /events/slug/{slug}` [V-live] |
| Tags | `GET /tags?limit=100` ; filter markets with `tag_id=` [V-live] |
| Search | `GET /public-search?q=fed%20rate&limit_per_type=5` → `{events:[…], tags:[…], profiles:[…]}` [V-live] |

**Market fields (seen live):** `id, question, conditionId, slug, endDate, startDate, outcomes, outcomePrices, clobTokenIds, positionIds, volume, volumeNum, volume24hr, volume1wk, liquidity, liquidityNum, bestBid, bestAsk, spread, lastTradePrice, oneHourPriceChange, active, closed, restricted, negRisk, orderPriceMinTickSize, orderMinSize, events[], groupItemTitle, sportsMarketType, feeSchedule, resolutionStatus, version ("v1"|"v2")`.
**Event fields:** `id, ticker, slug, title, description, startDate, endDate, liquidity, volume, volume24hr, openInterest, negRisk, markets[], tags[]`.

Gotchas:
- `outcomes`, `outcomePrices` and `clobTokenIds` are **JSON-encoded strings**, e.g. `"[\"0.175\", \"0.825\"]"`. You must `json.loads()` them [V-live]. `positionIds` is a real array.
- `volume` and `liquidity` are strings. Use `volumeNum` and `liquidityNum` for numbers.
- There are two market versions. Docs say `clobTokenIds` is `null` for `version: "v2"` and `positionIds` is `null` for v1 [V-docs]. The live v2 market we saw had **both** filled. Read `clobTokenIds ?? positionIds`.
- Without `closed=false`, results include resolved markets. `closed=any` requires an id filter (else 422) [V-docs].
- `restricted: true` marks geo-restricted markets (sports etc.).
- Rate limits [V-docs]: Gamma general 4,000 req/10 s; `/markets` 300/10 s; `/events` 500/10 s; `/public-search` 350/10 s; `/tags` 200/10 s. The limits are IP-based and throttle (queue) rather than hard-fail.

### 1.2 CLOB API (prices, book, history)

`token_id` = one element of `clobTokenIds` (one per outcome; YES is usually index 0).

```bash
curl "https://clob.polymarket.com/midpoint?token_id=$TOK"            # {"mid":"0.175"}
curl "https://clob.polymarket.com/price?token_id=$TOK&side=buy"      # {"price":"0.37"}
curl "https://clob.polymarket.com/spread?token_id=$TOK"              # {"spread":"0.01"}
curl "https://clob.polymarket.com/book?token_id=$TOK"                # bids/asks
curl -X POST https://clob.polymarket.com/prices -H 'content-type: application/json' \
     -d '[{"token_id":"'$TOK'","side":"BUY"}]'                        # batch
curl "https://clob.polymarket.com/prices-history?market=$TOK&interval=1d&fidelity=60"
# -> {"history":[{"t":1796310005,"p":0.44}, ...]}
```
All of the above are [V-live]. `prices-history` params: `market` (= token id), `interval` (`1m,1h,6h,1d,1w,max`) or `startTs`/`endTs`, `fidelity` (minutes) [I: param list from memory; the `interval=1d&fidelity=60` call is V-live].

Gotchas [V-live]:
- **`/price?side=buy` returns the best bid and `side=sell` returns the best ask.** This is the reverse of what you'd guess. For "cost to buy YES now" use `side=sell` or `bestAsk` from Gamma.
- `/book` returns `bids` sorted **ascending**, so the best bid is the *last* element. Book keys: `market, asset_id, timestamp, hash, bids, asks, min_order_size, tick_size, neg_risk, last_trade_price`.
- Rate limits [V-docs]: `/book` and `/price` 1,500/10 s, `/prices` and `/books` 500/10 s, `/prices-history` 1,000/10 s.

### 1.3 Data API v2 (positions by wallet)

**The v1 Data API is retired.** `GET /positions?user=` and `/value` return `{"error":"Data API v1 has been retired"}` [V-live]. Every route is now under `/v2`.

```bash
curl "https://data-api.polymarket.com/v2/positions?user=0xADDR&limit=50"
curl "https://data-api.polymarket.com/v2/value?user=0xADDR"        # {"data":{"proxy_wallet":..,"value":34.23}}
curl "https://data-api.polymarket.com/v2/trades?limit=50"           # global or ?user=
curl "https://data-api.polymarket.com/v2/prices-history?token_id=$TOK&interval=1d"
```
All [V-live]. Position row fields (snake_case) [V-live]: `proxy_wallet, token_id, condition_id, outcome, outcome_index, opposite_token_id, title, slug, event_slug, current_size, avg_price, current_price, current_value, entry_cost_usdc, total_cost_usdc, realized_pnl, unrealized_pnl, percent_pnl, status (OPEN|REDEEMABLE|REDEEMABLE_LOST|MERGEABLE|CLOSED), redeemable, mergeable, negative_risk, end_date`.

Gotchas [V-docs]:
- The response is wrapped as `{data:[…], pagination:{limit,offset,has_more,next_cursor}}`. Pagination is **cursor-only**: `offset` returns 400. Keep re-sending filters with the cursor.
- `user` is the Polymarket **proxy wallet** (Polygon), not the EOA the user signs with.
- `/v2/prices-history` uses `token_id`, not `market` (it returns 400 with a helpful message).
- Rate limits: v2 general 800/10 s; `/v2/positions` 200/10 s.

---

## 2. Kalshi (keyless public market data)

Base: `https://api.elections.kalshi.com/trade-api/v2`. The name says "elections", but it serves all markets. **No auth for market-data GETs** [V-live]. Must be called from the backend (CORS 403, see above).

| Purpose | Request [V-live] |
|---|---|
| Markets | `GET /markets?status=open&series_ticker=KXFED&limit=100&cursor=…` |
| Events | `GET /events?status=open&limit=100` ; `GET /events/{event_ticker}?with_nested_markets=true` |
| Series | `GET /series/{series_ticker}` ; `GET /series?category=Economics` |
| Orderbook | `GET /markets/{ticker}/orderbook` |
| Candles | `GET /series/{series}/markets/{ticker}/candlesticks?start_ts=&end_ts=&period_interval=1440` (1, 60 or 1440 minutes) |
| Batch candles | `GET /markets/candlesticks?market_tickers=A,B&start_ts=&end_ts=&period_interval=60` |
| Trades | `GET /markets/trades?ticker=…&limit=100` |
| Historical cutoff | `GET /historical/cutoff` → `{market_settled_ts, trades_created_ts, …}` (2026-10-05 today) |

**Market fields [V-live]:** `ticker, event_ticker, title, subtitle, yes_sub_title, no_sub_title, status ("active"), market_type, open_time, close_time, expected_expiration_time, yes_bid_dollars, yes_ask_dollars, no_bid_dollars, no_ask_dollars, last_price_dollars, previous_price_dollars, volume_fp, volume_24h_fp, open_interest_fp, yes_bid_size_fp, yes_ask_size_fp, strike_type, floor_strike, cap_strike, rules_primary, rules_secondary, price_ranges, result`.
**Candle fields:** `end_period_ts, yes_bid{open,high,low,close}_dollars, yes_ask{…}_dollars, price{previous_dollars,…}, volume_fp, open_interest_fp`.

Gotchas:
- Prices are **decimal-dollar strings** (`"0.0700"`), and sizes and volumes are `_fp` strings. The old integer-cent fields (`yes_bid`, `volume`) are gone [V-live].
- The query filter is `status=open`, but the response says `status: "active"`.
- The **orderbook has only bids**: `orderbook_fp: {yes_dollars:[[price,size]…], no_dollars:[…]}`. The YES ask = 1 − best NO bid [V-live].
- Data on markets settled before `/historical/cutoff` lives under `/historical/*` endpoints [V-live cutoff; I: exact historical paths].
- The "Implied probability" to display is the mid of `yes_bid_dollars` and `yes_ask_dollars`. Fall back to `last_price_dollars` when the spread is wide.
- Many `KXMVE…` "multivariate" parlay markets flood `/markets`. Filter by `series_ticker`, or use `/events`.
- Rate limits [V-docs]: Basic tier is 200 read "tokens"/s (≈20 req/s at 10 tokens each). Unauthenticated requests are billed to an IP budget whose number isn't published. Responses carry `Cache-Control: max-age=15`, so cache 15 s in Redis.

```bash
curl "https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker=KXFED&status=open&limit=5"
```

---

## 3. Solana-native prediction markets (the "hedge" button)

### Status check (late 2026)

| Venue | Status | Public API | Can a user buy outcomes on Solana today? |
|---|---|---|---|
| **Jupiter Prediction API** (aggregates Polymarket, Kalshi, BisonFi "Forecast") | live, beta | **yes, keyless at 0.5 RPS** [V-live] | **Yes, for Polymarket-backed markets.** We built an unsigned tx keyless [V-live]. Kalshi-backed buys returned `kalshi_buys_disabled` today [V-live] |
| DFlow (Kalshi tokenization) | the old dev metadata host `dev-prediction-markets-api.dflow.net` **no longer resolves**; prod `prediction-markets-api.dflow.net` returns 403 without a key [V-live]. Current DFlow docs (pond.dflow.net) list only spot and tokenized equities | key only | Indirectly, through Jupiter. Direct access needs a DFlow key [I] |
| Drift BET | **dead.** Drift was exploited for about $285M on 2026-04-01, rebranded as Velocity DEX (perps only), and Velocity **halted trading 2026-11-25** [I, multiple news sources]. `data.api.drift.trade` and `dlob.drift.trade` don't respond [V-live] | no | No |
| Hedgehog Markets | ~$46K TVL and zero recent volume on DefiLlama [I] | no useful API | No |
| PREDICT pm-AMM (`@pm-amm/sdk` 0.2.0, Paradigm pm-AMM on Solana) | **devnet**, unaudited. Program `GV1FMGHRYBjQLaghE5fnGuYCuCcpdt3GD5xEX3TwN16y`, faucet mUSDC [V-npm + I: entrants' repos] | SDK (on-chain) | Devnet only. It has its own $1k hackathon bounty (traction-judged) |

### 3.1 Jupiter Prediction API (recommended hedge rail)

Base `https://api.jup.ag/prediction/v1` (`lite-api.jup.ag` works too) [V-live]. Keyless = 0.5 req/s; a free key (`x-api-key`) gets 1 req/s; paid starts at 10 req/s [V-docs]. **Geo:** buy orders from US, South Korea or Australia IPs are rejected with `unsupported_region` [V-docs]. The demo must run from an allowed region, and the server must call from the user's side or the user signs (the order is built for `ownerPubkey`).

Discovery [V-live]:
```bash
curl "https://api.jup.ag/prediction/v1/events?limit=20"                 # ?provider=polymarket|kalshi|bisonfi, category=economics
curl "https://api.jup.ag/prediction/v1/events/search?query=bitcoin&limit=5"
curl "https://api.jup.ag/prediction/v1/markets/POLY-3215008"
curl "https://api.jup.ag/prediction/v1/orderbook/POLY-3215008"          # {"yes":[[priceCents,size]…],"no":[…]}
curl "https://api.jup.ag/prediction/v1/positions?ownerPubkey=<PUBKEY>"
curl "https://api.jup.ag/prediction/v1/trading-status"                  # {"trading_active":true}
```
Event fields: `eventId ("POLY-…", "OAIAGI", "BISON-…"), category, tags, metadata{title,slug,closeTime,series,imageUrl}, volumeUsd, markets[]`. Market fields: `provider, marketId, status, title, openTime, closeTime, outcomes, clobTokenIds, conditionId, pricing{buyYesPriceUsd, sellYesPriceUsd, buyNoPriceUsd, sellNoPriceUsd, volume}`.
**Prices are micro-USD integers**: `buyYesPriceUsd: 928000` = $0.928 [V-live]. The `clobTokenIds` and `conditionId` fields map directly to Polymarket, so our Polymarket mapping can be reused 1:1.

Buy outcome tokens (one-click hedge) [V-live: we built an unsigned tx keyless with USDC]:
```bash
curl -X POST https://api.jup.ag/prediction/v1/orders -H 'content-type: application/json' -d '{
  "ownerPubkey":"<USER_PUBKEY>",
  "marketId":"POLY-3215008",
  "isYes":true, "isBuy":true,
  "depositAmount":"5000000",                                   # 5 USDC, 6 decimals, minimum $5
  "depositMint":"EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"  # USDC (JupUSD: JuprjznTrTSp2UFa3ZBUFgwdAmtZCq4MQCwysN55USD)
}'
```
The response contains `transaction` (base64 VersionedTransaction), `txMeta{blockhash,lastValidBlockHeight}`, `requiredSigners`, `externalOrderId` and `order{orderPubkey, positionPubkey, contractsDecimal, maxBuyPriceUsd, orderCostUsd, newPayoutUsd, estimatedTotalFeeUsd}`, plus `execution{endpoint:"/api/v1/execute", context}`.
Flow: the wallet signs → you either `POST /execute` with the signed tx and `execution.context`, or send it through your own RPC → poll `GET /orders/status/{orderPubkey}` (`created|partiallyfilled|filled|failed`). Wait a few slots first, because early polls return "no order history" [V-docs]. Sell with `DELETE /positions/{positionPubkey}`. Claim winnings with `POST /positions/{pubkey}/claim`.

Gotchas: the API is beta and subject to breaking changes; the minimum is $5 (`400 Minimum order is $5`); fees come back in `estimatedVenueFeeUsd`; Kalshi markets can be `kalshi_buys_disabled`. **Show the hedge button only for `provider=="polymarket"` (or `bisonfi`), and fall back to "view on Kalshi" otherwise.** This is mainnet with real USDC, so the demo needs a funded wallet with ≥ $5 USDC plus SOL for fees.

### 3.2 PREDICT pm-AMM (devnet, optional bounty)
`npm i @pm-amm/sdk` (0.2.0, source github.com/sparkfun-labs/pm-amm). It creates markets (min duration 600 s; the creator earns 50% of the 2% fee) and swaps YES/NO on devnet with faucet mUSDC [I from entrant repos]. Use it only if we want a devnet "simulate hedge" path. The bounty is judged on real on-chain traction.

---

## 4. Solana perps for hedging

### 4.1 Phoenix Perpetuals (recommended; Phoenix is a judging partner)
REST `https://perp-api.phoenix.trade`, WS `wss://perp-api.phoenix.trade/v1/ws`. Docs at docs.phoenix.trade, OpenAPI at `docs.phoenix.trade/openapi/phoenix-public-api.json`. SDK `@ellipsis-labs/rise` (TS, 0.12.1) and Rust crate `phoenix_rise`.

**115 markets live [V-live]: 56 crypto, 52 US equities, 4 commodities, plus FX.** Equities include AAPL, MSFT, NVDA, TSLA, AMZN, GOOGL, META, COIN, MSTR, HOOD, PLTR, **SPY, QQQ, TLT**, GOLD, SILVER, WTIOIL, EURUSD, GBPUSD, USDJPY. That means a brokerage holding (e.g. NVDA in Trading 212) can be hedged **on Solana** with a short NVDA perp, or a whole portfolio with a short SPY or QQQ. This is the strongest "why Solana" story we have.

Keyless reads [V-live]:
```bash
curl https://perp-api.phoenix.trade/v1/view/exchange/markets        # symbol, assetId, marketStatus, metadata{name,assetClass,calendar,earningsDates}, tickSize, baseLotsDecimals, takerFee, makerFee, leverageTiers, fundingIntervalSeconds, statsSnapshot
curl https://perp-api.phoenix.trade/v1/market/SOL/mark-price        # {"slot":…,"symbol":"SOL","markPrice":{"price":65.53,…}}
curl https://perp-api.phoenix.trade/v1/view/orderbook/NVDA          # {"bids":[[px,size]…],"asks":[…]}
curl "https://perp-api.phoenix.trade/v1/candles_v2/SOL?timeframe=1h&from=<ms>&to=<ms>"   # [V-docs] bars{time,open,high,low,close,volume,isFinal}
```
Order building [V-docs]: `POST /v1/ix/place-isolated-market-order` with body `{authority, symbol, side, quantity|numBaseLots, transferAmount, targetLeverage, isReduceOnly, tpSl…}`. This returns an **array of instructions** (`programId, keys[{pubkey,isSigner,isWritable}], data:[bytes]`), not a serialized tx. The client assembles the tx and the wallet signs it. Related endpoints: `…/place-isolated-limit-order`, stop-loss, and attached-conditional builders.
Onboarding [V-docs]: a new wallet must first register a trader account via `POST /v1/exchange/build-register-ixs` → sign → `POST /v1/exchange/send-register-ixs`, or use the phoenix.trade UI. No invite code is required (referral optional). Authenticated (JWT via wallet-signature login) endpoints exist for trader state.
Gotchas: equity perps follow a market calendar (`us_equities_extended`, after-hours flags) and have `isolatedOnly` and `openInterestCapBaseLots` limits. Collateral is USDC (SOL accepted as collateral since Sep 2026 [I]). Geo terms aren't covered in the docs [I: check ToS].

### 4.2 Jupiter Perps (crypto only: SOL, ETH, BTC)
`https://perps-api.jup.ag/v1`, keyless, with an OpenAPI page at `/v1/docs` [V-live]:
`GET /market-stats?mint=So111…112` (price, 24h change, volume), `GET /pool-info?mint=` (borrow rates, open fee 0.06%, available liquidity), `GET /jlp-info`, `GET /positions?walletAddress=` → `{dataList,count}`. `POST /positions/increase` takes `{asset, inputToken, inputTokenAmount, leverage|sizeUsdDelta, side, maxSlippageBps, walletAddress, tpsl}` and returns a base64 tx plus a quote with `liquidationPriceUsd`, `openFeeUsd`, etc. (paths and fields are V-live from the embedded spec; the POST itself was not called). There are also `/positions/decrease`, `/positions/close-all`, `/tpsl`, `/orders/limit` and `/transaction/execute`. Minimum collateral $10 and up to 250x leverage [I]. Useful to hedge SOL/ETH/BTC wallet exposure.

### 4.3 Drift / Velocity
Don't build on it. See section 3 (exploit, rebrand, trading halted 2026-11-25) [I]. `@velocity-exchange/sdk` 0.27.0 exists on npm [V-live].

---

## 5. Solana wallet portfolio reading

### 5.1 Plain RPC (keyless, backend only)
```bash
curl https://api.mainnet-beta.solana.com -H 'content-type: application/json' -d '{"jsonrpc":"2.0","id":1,
 "method":"getTokenAccountsByOwner","params":["<OWNER>",{"programId":"TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"},{"encoding":"jsonParsed"}]}'
```
[V-live] The fields are `value[].account.data.parsed.info.{mint, tokenAmount{amount,decimals,uiAmountString}}`. **Call it twice**, once more with `TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb` (Token-2022: Jupiter prediction outcome mints, PYUSD, many RWAs) [I: Jupiter docs say outcome mints are Token-2022]. `getBalance` gives native SOL in lamports. The public RPC is rate-limited and blocks browser origins, so put Helius in the frontend.

### 5.2 Helius DAS (free key)
`https://mainnet.helius-rpc.com/?api-key=KEY` (also `devnet.`) [V-docs]. The free plan has 1M credits/month, 10 RPC req/s and **2 DAS req/s**, with 10 credits per DAS call [V-docs]. **Our project's dashboard (2026-12-06) shows lower limits: RPC, DAS and getProgramAccounts 5 req/s each, Enhanced APIs / sendTransaction / getValidityProof 1 req/s, no sendBundle or requestAirdrop**; the wallet reader paces Helius calls to stay under 5/s. Hackathon perk: one month of the Developer plan free (message Brady on Telegram with your signup email) [V-docs, hackathon page].
```json
{"jsonrpc":"2.0","id":"1","method":"getAssetsByOwner","params":{"ownerAddress":"<OWNER>","page":1,"limit":1000,
 "options":{"showFungible":true,"showNativeBalance":true}}}
```
The current spec names the object `options` (older examples use `displayOptions`) [V-docs]. Item fields: `id` (mint), `interface` (`FungibleToken`, `FungibleAsset`, `V1_NFT`…) and `content.metadata{name,symbol}`. Fungibles carry `token_info{balance, decimals, symbol, price_info{price_per_token,total_price}}` and the result carries `nativeBalance{lamports,price_per_sol,total_price}` [I: well-known shape, not in the fetched spec page]. Helius prices only cover top tokens, so price everything with Jupiter instead.

### 5.3 Jupiter Price API v3 and Tokens v2 (keyless)
```bash
curl "https://lite-api.jup.ag/price/v3?ids=So11111111111111111111111111111111111111112,EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
# {"So111…":{"usdPrice":65.38,"decimals":9,"priceChange24h":2.64,"liquidity":7.3e8,"blockId":…,"createdAt":…}, …}
curl "https://lite-api.jup.ag/tokens/v2/search?query=JUP"   # id,name,symbol,icon,decimals,circSupply,fdv,holderCount,tokenProgram…
```
[V-live] **Price v2 is gone (404)** [V-live]. Both `api.jup.ag` and `lite-api.jup.ag` answer keyless. Limits: keyless 0.5 req/s, free key 1 req/s [V-docs]. Batch up to ~50 ids per call [I] and cache in Redis (30–60 s). The response is keyed by mint, and unknown or illiquid mints are simply missing from it.

### 5.4 Wallet connect in React (Vite)

Two viable paths [V-npm versions, 2026-12-04]:

| | Legacy-but-proven | New official |
|---|---|---|
| Packages | `@solana/wallet-adapter-react` 0.15.40, `-react-ui`, **`@solana/web3.js@1`** | `@solana/kit` 8.6.0, `@solana/react` 8.6.0, `@solana/kit-plugin-wallet` 0.23.0, `@solana/kit-plugin-rpc` |
| Discovery | `<WalletProvider wallets={[]}>`: Wallet Standard auto-detects Phantom and Solflare, so no adapter bundle is needed | Wallet Standard built in |
| Hooks | `useWallet()`, `useConnection()`, `WalletMultiButton` | `useWallets(client)`, `useConnect(client)`, `useConnectedWallet(client)`, `useWalletStatus(client)` from `@solana/kit-plugin-wallet/react` |
| Fit for Jupiter's base64 tx | `VersionedTransaction.deserialize(Buffer.from(tx,'base64'))` → `signTransaction` (examples everywhere) | Kit transaction decoder + signer (fewer examples) |

Gotcha [V-live]: `npm i @solana/web3.js` now installs **3.x**, while wallet-adapter peers on `^1.99.0`. Pin `@solana/web3.js@1`. Solana's docs call wallet-adapter legacy and recommend Kit for new apps [I: docs page rate-limited us; from search summary]. **For a 4-day hackathon: wallet-adapter + web3.js 1.x.** Every partner API example (Jupiter, Phoenix instructions) maps to it trivially, and Solflare and Phantom both work through Wallet Standard. Use a ready-made UI button (Solflare is a judge, so make sure it shows prominently).

Memo attestation on devnet (wallet-adapter version):
```ts
import { Connection, PublicKey, Transaction, TransactionInstruction } from '@solana/web3.js';
const MEMO = new PublicKey('MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr'); // SPL Memo v2 (deployed devnet+mainnet)
const conn = new Connection('https://api.devnet.solana.com', 'confirmed');
const ix = new TransactionInstruction({ programId: MEMO, keys: [{ pubkey: wallet.publicKey!, isSigner: true, isWritable: false }],
  data: new TextEncoder().encode(JSON.stringify({ app:'sidereon', v:1, portfolioHash:'sha256:…', ts:Date.now() })) });
const tx = new Transaction().add(ix);
const sig = await wallet.sendTransaction(tx, conn);          // from useWallet()
await conn.confirmTransaction(sig, 'confirmed');              // link https://explorer.solana.com/tx/${sig}?cluster=devnet
```
The Kit equivalent is `getAddMemoInstruction({ memo })` from `@solana-program/memo` 0.16.0. **Note:** that package defaults to the new program `Memo4c2pN8afCj432Lb7RMVKi9PbQnnW7ewFFaV3oAH`. Both it and the classic `MemoSq4g…` are executable on devnet and mainnet [V-live: getAccountInfo]. The user's wallet must be switched to devnet (Phantom/Solflare settings), and needs devnet SOL from faucet.solana.com (RPC `requestAirdrop` is heavily rate-limited [I]). Keep memos ≤ ~500 bytes and put only hashes in them, never holdings.

---

## 6. Brokerage & other portfolio imports

### 6.1 Trading 212 Public API (beta; user-supplied key)
Base `https://live.trading212.com` (or `https://demo.trading212.com` for paper). Auth is **HTTP Basic `base64(API_KEY:API_SECRET)`**; the legacy raw-key header still works [V-docs: OpenAPI `docs.trading212.com/_bundle/api.yaml`]. The user creates the key in web settings with the `portfolio` (+ `account`) scope. The secret is shown once, and keys can be IP-restricted. Only Invest and Stocks ISA accounts are supported (not CFD, not SIPP).

| Endpoint [V-docs spec] | Limit |
|---|---|
| `GET /api/v0/equity/positions` (`?ticker=AAPL_US_EQ`) | 1 req/1 s |
| `GET /api/v0/equity/account/summary` | 1 req/5 s |
| `GET /api/v0/equity/metadata/instruments` | 1 req/50 s |
| `GET /api/v0/equity/history/orders`, `/dividends`, `/transactions`, `/pies` | – |

Position fields: `instrument{ticker, isin, name, currency}, quantity, quantityAvailableForTrading, quantityInPies, averagePricePaid, currentPrice, createdAt, walletImpact{currency, currentValue, totalCost, unrealizedProfitLoss, fxImpact}`.
Gotchas: the **old `/api/v0/equity/portfolio` endpoints are no longer in the spec** (renamed to `/equity/positions`), and blog posts are stale. Tickers look like `AAPL_US_EQ` or `VUSAl_EQ`: map them to ISIN → Yahoo or Phoenix symbol via `instrument.isin`/`ticker`. Limits are per account, so cache. Store keys encrypted server-side, never in the browser.

### 6.2 Interactive Brokers (Web API)
Retail accounts **can't use OAuth**. Only the Client Portal Gateway works (a local Java gateway at `https://localhost:5000/v1/api`, self-signed cert, manual browser login with 2FA about every 24 h) [I: IBKR Campus reply 2026-11-10]. Endpoints: `GET /portfolio/accounts`, then `GET /portfolio/{accountId}/positions/0` (paged), `GET /portfolio/{id}/ledger`, and `POST /tickle` for keepalive [I]. **Not demo-able in a hosted app. Use SnapTrade or IBKR Flex/CSV export instead.**

### 6.3 SnapTrade (aggregator; best "connect brokerage" UX)
Base `https://api.snaptrade.com/api/v1`. Every call is signed (`clientId`, `timestamp` and an HMAC `Signature` from the consumer key) [V-docs spec]. Use the official SDKs `snaptrade-python-sdk` (13.4.20) or `snaptrade-typescript-sdk`. Flow: `POST /snapTrade/registerUser` → `POST /snapTrade/login` (returns the Connection Portal URL; the user links a broker) → `GET /accounts/all` → `GET /accounts/{id}/positions/all` and `/balances/v2` [V-docs paths]. `GET /brokerages` is keyless and lists **40 brokers including TRADING212, INTERACTIVE-BROKERS, ROBINHOOD, SCHWAB, FIDELITY, DEGIRO, ETORO, COINBASE, KRAKEN, WEBULL, VANGUARD** [V-live]. Pricing: Personal key free (≤ 20 connections, your own accounts); "Build" plan free with ≤ 5 connections, which is enough for a demo [I, Sept-2026 pricing]. One integration therefore covers T212 and IBKR.

### 6.4 Plaid Investments
`/link/token/create` (products `["investments"]`) → Link → `/item/public_token/exchange` → `/investments/holdings/get` (holdings `account_id, security_id, quantity, institution_price, institution_value, cost_basis`; securities `ticker_symbol, name, type, isin, cusip`) [V-docs]. The sandbox at `https://sandbox.plaid.com` is free (user `user_good`/`pass_good` [I]). It is US-centric, production needs approval, and it is billed per subscription. Use it as a secondary path only.

### 6.5 CSV fallback (always build this)
One upload endpoint with per-source column maps: T212 history export (`Action, Time, ISIN, Ticker, Name, No. of shares, Price / share, Currency…`) [I], IBKR Flex/Activity CSV, CoinMarketCap portfolio CSV export (exists since ~Aug 2024) [I], and a generic `symbol,quantity,avg_cost,currency`. **CoinGecko has no portfolio API or official export** (only 3rd-party Chrome extensions) [I]. **CMC has no portfolio API** either [I]. Both are CSV only.

### 6.6 EVM wallets (keyless)
- Native balance: any public RPC, e.g. `POST https://ethereum-rpc.publicnode.com {"method":"eth_getBalance","params":[addr,"latest"]}` [V-live]. ERC-20s: `eth_call balanceOf` per known token list (USDC, USDT, WETH…), or Multicall3 to batch.
- Token prices: `GET https://api.coingecko.com/api/v3/simple/token_price/ethereum?contract_addresses=0xa0b8…&vs_currencies=usd` [V-live].
- Full token discovery needs an indexer (Blockscout `/api/v2/addresses/{a}/token-balances` is keyless per its docs, but timed out from here [I], or a free Alchemy/Moralis key).
- Polymarket positions sit on Polygon, so read them via the Data API (section 1.3) using the proxy wallet.

---

## 7. Market prices (keyless)

| Source | Request | Status |
|---|---|---|
| **Yahoo chart** | `GET https://query1.finance.yahoo.com/v8/finance/chart/AAPL?range=1mo&interval=1d` → `chart.result[0].meta.regularMarketPrice`, `timestamp[]`, `indicators.quote[0].close[]` | [V-live] **needs a browser `User-Agent`**, otherwise 429 "Edge: Too Many Requests". No CORS. Unofficial with no SLA, so cache aggressively. Use suffixes for non-US (`VUSA.L`, `SAP.DE`) |
| Yahoo quote v7 | `/v7/finance/quote?symbols=` | [V-live] **401 (needs crumb/cookie): don't use** |
| **Stooq CSV** | `stooq.com/q/l/…`, `/q/d/l/…` | [V-live] **broken**: now a JS bot-challenge page or 404. Don't use |
| **Phoenix mark price** | `/v1/market/{SYM}/mark-price` | [V-live] keyless, CORS-open, 24/7 on-chain price for the 52 US equities. A nice "Solana-native" price, and it matches the hedge venue |
| Pyth Hermes | `GET https://hermes.pyth.network/v2/price_feeds?query=AAPL&asset_type=equity` (feed ids, keyless) | [V-live] metadata is keyless, but `/v2/updates/price/latest` returned **`unauthorized`** today. A key now appears to be needed [V-live observation] |
| **CoinGecko** | `GET https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,solana&vs_currencies=usd&include_24hr_change=true` | [V-live] CORS `*`. Keyless limits are IP-shared with no fixed number. A free Demo key gives 100 calls/min via header `x-cg-demo-api-key` [V-docs/I header name] |
| Jupiter Price v3 | section 5.3 | [V-live] all Solana SPL tokens |

---

## 8. World ID (brief)
World ID 4.0 / IDKit v4: `@worldcoin/idkit` (React) and `@worldcoin/idkit-core` 4.6.0 [V-npm]. Flow [I: docs.world.org summaries]:
1. Register the app in the Developer Portal to get `app_id`, `rp_id` and a signing key.
2. The backend signs an RP context (`@worldcoin/idkit-core/signing`).
3. The frontend calls `IDKit.request({app_id, action, rp_context}).constraints(IDKit.CredentialRequest("proof_of_human"))`. The user scans with World App.
4. The backend forwards the result **unmodified** to `POST https://developer.world.org/api/v4/verify/{rp_id}` (old host `developer.worldcoin.org`, old `/api/v1/verify/{app_id}` deprecated) and stores the `nullifier` to enforce one human per action.
5. Session proofs (`IDKit.createSession`/`proveSession`) support "sign in as a unique human".

No Solana verifier exists (on-chain verification is EVM-only), so verify off-chain and optionally write `hash(nullifier)` into our devnet memo attestation. Hackathon use: a "verified human" badge on shared hedge strategies or a leaderboard (sybil-resistant), or gating a free-tier AI analysis. Use the staging app id for the demo. World is a judging partner, so a light integration is cheap points.

---

## 9. Mapping holdings → markets (practical notes)
- Build the search index from Gamma `/events` + `/tags`, Kalshi `/series` + `/events`, and Jupiter `/events` (which already carries Polymarket `conditionId`/`clobTokenIds`, so the join is trivial). Refresh every 10–15 min into SQLite; prices live in Redis with a 15–60 s TTL.
- Useful macro series: Kalshi `KXFED` (Fed rate), CPI/inflation, recession and GDP series; Polymarket tags for crypto, Fed, elections and earnings. Phoenix market `metadata.earningsDates` gives earnings dates for the equity perps (the ticker → "earnings event" hook).
- A hedge suggestion has three venue options: (a) a Jupiter prediction buy (event risk, binary), (b) a Phoenix short perp (price risk on an equity or index such as SPY/QQQ/TLT/GOLD), (c) a Jupiter Perps short (SOL/ETH/BTC). Show cost, max payout and fees from the build responses before signing.
