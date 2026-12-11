<div align="center">

# Sidereon

### Know what's coming for your portfolio.

**Prediction markets as a real-time risk layer for every portfolio, settled on Solana.**

[**Live demo**](https://sidereon.xyz) · [**3-min video**](<VIDEO_URL>) · [Screenshots](#screenshots) · [The Rust engine](#the-rust-engine) · [The model](#the-model) · [Hackathon write-up](docs/SUBMISSION.md) · [MCP](docs/MCP.md)

![Engine](https://img.shields.io/badge/engine-Rust%20%2B%20WebAssembly-black) ![Speed](https://img.shields.io/badge/20k%20futures-3.5%20ms-orange) ![Solana](https://img.shields.io/badge/Solana-mainnet-9945FF) ![Backtest](https://img.shields.io/badge/VaR%20backtest-8%2C510%20portfolio--weeks-2ea44f) ![Tests](https://img.shields.io/badge/tests-677%20passing-2ea44f) ![MCP](https://img.shields.io/badge/MCP-20%20tools-blue) ![License](https://img.shields.io/badge/license-MIT-lightgrey)

</div>

---

> **"9% chance China moves on Taiwan by 2027. That would cost you $13,752. $1,175 of YES pays $13,050 if it happens.
> [Sign in Phantom]"**
>
> <sub>Sidereon with the demo portfolio "Maya" ($126k across IBKR, Trading 212, Phantom, Solflare and Polymarket), live odds, 7 Dec 2026</sub>

Every portfolio is a bet on events. Owning Nvidia is a bet on export rules, chip demand and Taiwan. Holding SOL is a
bet on ETF decisions, hacks and rates. An index fund is a bet on recession odds. Until now those bets were invisible:
investors found out which events they were exposed to when the price moved.

Prediction markets changed that. Real money now prices the future of almost everything, every second. But markets are
organised by *event*, and people think in *holdings*. **Sidereon is the missing translation layer.** It reads
everything you own, finds every live market that moves it, and tells you in dollars what each outcome does to *you*.
It simulates your portfolio's future 20,000 times in 3.5 milliseconds. When the bad case is too big, it sizes the
protection that pays you if the bad thing happens, and you sign it in one tap on Solana.

**Signed on Solana mainnet:** [Jupiter Prediction protection](<SOLSCAN_JUP>) · [Phoenix NVDA short](<SOLSCAN_PHOENIX>) · [NVDAx trim](<SOLSCAN_TRIM>) · [risk receipt](<SOLSCAN_RECEIPT>)

---

## Sidereon in numbers

| | |
|---:|---|
| **3.5 ms** | 20,000 simulated futures of a 10-holding portfolio exposed to 8 live events (Rust, all cores) |
| **7.8 million** | portfolio futures per second on one laptop (5,000,000 paths in 642 ms) |
| **38 ms** | 20,000 futures of a 100-holding fund book exposed to 50 events |
| **8.6 ms** | the same engine in your browser (WebAssembly, one thread): what-ifs never wait on a server |
| **2.9 × 10⁻¹¹ USD** | the largest gap between server and browser results on a $95k portfolio: the same model, bit for bit |
| **5,000+** | live prediction markets indexed from Polymarket and Kalshi (plus World), re-indexed every 5 minutes, quotes every 15 s |
| **16** | read-only account connectors: Solana, EVM and Bitcoin wallets, 5 brokers, 5 exchanges, prediction and perp positions |
| **27 years** | of market history behind the risk model (equities 1999–2026, crypto 2017–2026, VIX since 1990) |
| **73,635** | resolved prediction-market price rows (11,870 events) used to test whether market odds can be trusted |
| **8,510** | portfolio-weeks in the risk backtest: the shipped model breaches its 95% bad case 4.76% of the time (target 5%) |
| **3** | one-signature protections on Solana: outcome tokens, perp shorts, trims |
| **19 + 76** | MCP tools and REST endpoints: one engine for apps, AI assistants and risk teams |
| **677** | automated tests across Python, Rust and WebAssembly; ~81,000 lines of code |

<sub>Speed measured on a 12-thread Windows laptop, 90-day horizon, Student-t tails. Reproduce with the commands in [Benchmarks](#benchmarks).</sub>

---

## Screenshots

All images are in [`docs/screenshots/`](docs/screenshots/): the real app with the demo portfolio "Maya" and live odds.

**Today.** Net worth with a 90-day forecast cone priced by live odds, Sidereon's plan, and the best moves for this portfolio.

<img src="docs/screenshots/today.jpg" alt="Sidereon Today: net worth with a 90-day forecast cone priced by live odds, Sidereon's plan, and the best deals for this portfolio" width="100%">

<table>
  <tr>
    <td width="50%" valign="top"><img src="docs/screenshots/future.jpg" alt="Future: 20,000 simulated futures, the 90-day cone, the biggest risk in dollars and what drives the bad tail"><br><b>Simulate.</b> 20,000 futures priced by live odds: the cone, the biggest risk in dollars, where it hits and which events drive the bad tail.</td>
    <td width="50%" valign="top"><img src="docs/screenshots/protect.jpg" alt="Protect: coverage 0% to 49%, protection options across Jupiter and Phoenix, pay $1,175 to get $13,050"><br><b>Protect.</b> Coverage meter and protections across Jupiter Prediction and Phoenix, sized automatically: pay $1,175, get $13,050 if it happens.</td>
  </tr>
  <tr>
    <td valign="top"><img src="docs/screenshots/ask-answer.jpg" alt="Ask: if the Fed cuts in January you would gain about $1,927, with the markets, per-holding impact and a sized bet"><br><b>Ask.</b> Say what you think will happen. Sidereon finds the markets, prices it on your holdings and sizes a bet.</td>
    <td valign="top"><img src="docs/screenshots/plan.jpg" alt="Plan: five moves make the bad case $2,794 smaller, each reviewable, sign all five at once"><br><b>Plan.</b> Five small moves, each scored on the same 20,000 paths: a $2,794 smaller bad case, signed in one go.</td>
  </tr>
  <tr>
    <td valign="top"><img src="docs/screenshots/portfolio.jpg" alt="Portfolio: 12 holdings across 5 accounts, each with the event that moves it"><br><b>Portfolio.</b> Brokers, wallets and bets in one place, every holding next to the event that moves it.</td>
    <td valign="top"><img src="docs/screenshots/ask-chat.jpg" alt="Analyst: what could hurt my money most, answered with tools over the live engine"><br><b>Analyst.</b> Claude with tools over the same engine; the same tools are an MCP server for any AI assistant.</td>
  </tr>
</table>

**Exposure map.** How much each holding moves if each event happens.

<img src="docs/screenshots/exposure-map.jpg" alt="Exposure map: each holding's move if each live event happens" width="100%">

<p align="center">
  <img src="docs/screenshots/mobile-today.png" alt="Today on a phone" width="230">
  <img src="docs/screenshots/mobile-portfolio.png" alt="Portfolio on a phone" width="230">
  <img src="docs/screenshots/mobile-ask.png" alt="The analyst on a phone" width="230">
  <br><sub>On a phone, including inside the Phantom and Solflare in-app browsers.</sub>
</p>

---

## Why now

- **Prediction markets became a real-money pricing layer for the world.** About **$44–50 billion** traded in 2025
  ([Keyrock/Dune](https://www.tokenpost.com/news/insights/19580), [PredictionIndex](https://www.odaily.news/en/post/5208620)),
  and Kalshi alone grew more than 10x in a year. Elections, rates, inflation, wars, tech launches, ETF approvals and
  hacks all carry a live price.
- **Stocks moved on-chain.** About **2.2 million addresses** hold tokenized stocks on Solana
  ([Crowdfund Insider, Dec 2026](https://www.crowdfundinsider.com/2026/12/326745-solana-sol-tokenized-stocks-hit-2-2m-holders-as-xstocks-volume-surges-to-11b/)).
  NVDAx sits in the same wallet as SOL.
- **Prediction markets moved into wallets.** World runs Phantom's Predict tab outside the US
  ([Phantom help](https://help.phantom.com/hc/en-us/articles/47187740851731-Trade-predictions-in-Phantom)), putting
  event markets one tap away from more than 20 million Phantom users
  ([CoinMarketCap](https://coinmarketcap.com/academy/article/world-solana-prediction-market-phantom-wallet-launch)).
- **Equity perps arrived on Solana.** Phoenix lists US stocks, indices, gold and Treasuries as perps, so a stock
  holder can protect a position on-chain at any hour.

The pieces exist: odds, holdings and instruments, on one chain. Nobody had connected them to the question every
investor asks: **"What does this mean for *my* money, and what do I do about it?"** Today the answer is a scenario
deck at an institution. **62% of US adults own stocks**
([Gallup](https://news.gallup.com/poll/266807/percentage-americans-owns-stock.aspx)), and hundreds of millions more
people hold stocks and crypto around the world. None of them can see their event risk. Sidereon gives every one of
them institution-grade event-risk analysis for free, in under a minute.

---

## What it does

### 1 · Connect: 16 read-only connectors, no sign-up

| Kind | Sources |
|---|---|
| **Solana wallets** | Phantom, Solflare, any address (watch-only, up to 25 per account). SPL and Token-2022 tokens, native stake accounts, liquid-staking tokens, and **20 verified xStock mints treated as the real stock** (matched by issuer, not ticker) |
| **Brokers** | Trading 212, Interactive Brokers (Flex), Alpaca, Tradier, eToro (read-only keys) |
| **Exchanges** | Binance, Coinbase, Kraken, OKX, Bybit (read-only keys, via CCXT) |
| **Other chains** | Ethereum, Base, Arbitrum, Optimism, Polygon (Blockscout); Bitcoin addresses, with **xpub/ypub/zpub derived locally** (BIP32, gap limit 20) |
| **Bets and perps** | Polymarket, Jupiter Prediction and World positions; open Phoenix perps (a short correctly offsets the stock it hedges) |
| **Anything else** | CSV (IBKR, Trading 212, Coinbase, CoinMarketCap formats), manual entry, or one of four demo portfolios |

Keyless sources re-sync every 5 minutes. Saved keys are read-only and encrypted at rest.

### 2 · Foresee

Every holding is matched to the live markets that move it. Each event card shows **your dollar result if YES, if NO,
and the swing**, with venue, volume and match confidence. Materiality tiers (**act / watch / quiet**, with
hysteresis) keep the product calm: most days say "nothing urgent", and Sidereon speaks up only when something matters.

### 3 · Simulate

20,000 correlated, fat-tailed futures, with each event as a jump priced by its market. You see:
- the 30, 90 and 365-day cone, the expected value, and the bad case (1 in 20),
- the chance of losing 10% and the chance of a 20% dip,
- **which events drive the bad tail**,
- "what changed since yesterday", attributed to the event that caused it.

Type a belief ("I think a recession hits next year") or drag any event's odds, and the forecast redraws instantly in
your browser.

### 4 · Protect: one signature, non-custodial

| Protection | Venue | When it fits |
|---|---|---|
| **Outcome token** | Jupiter Prediction (Polymarket-backed markets on Solana), World | The event itself is tradable: it pays out if the event happens, and your upside is kept |
| **Perp short** | Phoenix (US equities, indices, gold, Treasuries, crypto) | A holding-level hedge, with stop-loss and take-profit built in |
| **Trim** | Jupiter Swap | Sell part of a Solana-held position (NVDAx, SOL, any token) into USDC |

Sizes are automatic (see [Decisions](#decisions)). The ticket shows cost, payout, the bad case before and after, and
how much of the modelled loss the payout covers. Phoenix onboarding happens in-app: one signature opens the account
(Phoenix co-signs) and one deposits margin.

### 5 · Check, prove and share

- **Coverage meter.** Reads the Jupiter Prediction and Phoenix positions your wallet actually holds: "2 of 3 top risks
  protected", with the bad case before and after.
- **Risk receipts.** A SHA-256 of your risk snapshot goes into an SPL Memo transaction. A public verify page re-reads
  it from the chain, recomputes the hash and shows ✓ with the block time. Anyone holding the receipt file can verify
  it without our server.
- **Blinks and Solana Pay.** Any protection becomes a Blink anyone can sign from a post, or a QR code to sign on a
  phone (Phantom, Solflare).

### 6 · Autopilot and alerts

WHEN→THEN rules, many of them created automatically for "watch" events: "if Taiwan odds go above 44%, prepare my
protection", or "every Monday at 08:00, check my plan". Alerts arrive in the app, as **Solflare wallet
notifications**, on Telegram or on WhatsApp. Autopilot never trades: it prepares a ticket and you sign.

---

## How Solana is used

**The whole loop lives on Solana: your stocks, the odds, the protection, the proof and the sharing.**

| Step | What happens | On Solana |
|---|---|---|
| **Hold** | The wallet is the account; xStocks count as stock next to SOL, LSTs, stake accounts and SPL tokens | Phantom, Solflare, Helius RPC |
| **Know** | Holdings are matched to the Polymarket markets Jupiter lists on Solana and to World's native markets | Jupiter Prediction, World |
| **Protect** | Outcome token, perp short or trim, one signature each | Jupiter Prediction, Phoenix, Jupiter Swap, World Lander |
| **Check** | The coverage meter reads positions by wallet | Jupiter Prediction and Phoenix reads |
| **Prove** | Risk receipts anyone can verify | SPL Memo, block time as the timestamp |
| **Share** | A protection becomes a Blink or a Solana Pay QR | Solana Actions, Solana Pay |

- **One wallet, every instrument.** NVDAx, the outcome token that protects it and the Phoenix NVDA perp sit side by
  side under one signature. That combination exists only on Solana.
- **Micro-protections make sense.** A $5–$50 protection is worth buying when the fee is a fraction of a cent and
  settlement takes under a second.
- **Distribution is native.** Blinks, Solana Pay and wallet notifications turn a risk alert into a one-tap action
  wherever the user is.

Remove Solana and what is left is a read-only dashboard.

---

## How CoinGecko API is used

**CoinGecko is Sidereon's market-data layer for crypto and for everything that trades on Solana**, from SOL to
tokenized stocks to long-tail SPL tokens. One tier-aware client ([`coingecko.py`](backend/app/providers/prices/coingecko.py))
serves the whole app with a paid key (Analyst plan, `pro-api.coingecko.com`), a Demo key or no key at all.

| What Sidereon does | CoinGecko endpoint | Where |
|---|---|---|
| **Prices every crypto holding.** Crypto by coin id; well-known Solana mints by their coin; any other mint (xStocks, long-tail tokens) from its on-chain pools, including at wallet sync. Jupiter is only the fallback | `/simple/price`, `/onchain/simple/networks/solana/token_price/{mints}` | `SolanaTokenPrices`, `CoinGeckoPrices` |
| **Gives every Solana token its own risk model.** A year of history feeds the GJR-GARCH volatility and factor betas per holding, so NVDAx or a long-tail token is modelled on its own prices instead of a class average. Tokens CoinGecko does not list as coins use their deepest pool's candles | `/coins/{id}/market_chart`, `/coins/solana/contract/{mint}/market_chart`, `/onchain/networks/solana/pools/{pool}/ohlcv/{tf}` | `portfolio_history.py` → `quant.py` |
| **Prices wallet tokens on other chains live.** EVM tokens outside the catalog are priced and charted by contract address, instead of freezing the explorer's price at sync | `/onchain/simple/networks/{eth,base,arbitrum,optimism,polygon_pos}/token_price`, `/coins/{platform}/contract/{address}/market_chart` | `CoinGeckoTokenPrices`, `evm_wallet.py` |
| **Drives the crypto factors.** BTC, ETH and SOL factor returns (the betas every crypto holding loads on) come from CoinGecko daily history; coin logos from its search | `/coins/{id}/market_chart`, `/search` | `quant.py`, `logos.py` |
| **Exit liquidity: "can you get out?"** For every position held in a Solana wallet: liquidity and 24h volume of the pools that pair it with USDC/USDT/SOL, the cost of selling all of it now, days to exit at 10% of daily volume, the largest sale under 1% impact, and each xStock's premium to its share | `/onchain/networks/solana/tokens/{mint}`, `/onchain/networks/solana/tokens/{mint}/pools` | [`liquidity.py`](backend/app/services/liquidity.py), `GET /api/liquidity`, MCP `get_exit_liquidity`, Portfolio tab |
| **Liquidity-aware sizing.** An automatic trim never sells more than the token's CoinGecko depth absorbs under 1% estimated impact; without a Jupiter quote, its cost is estimated from the same pools | same | [`trim.py`](backend/app/services/trim.py) |

**Getting the numbers right.** Pool data needs care, and the code checks it:
- **Fake reserves.** A pool's reported reserve counts as depth only if it pairs the token with an exit asset and its
  24h volume backs the reserve up. Without that check, SOL's largest pools by reserve would be memecoin pairs
  reporting billions.
- **Measured impact.** The cost of selling a whole position is measured as the gap between a live Jupiter quote for
  all of it and a ~$100 sale's price, so a gap between price sources is never counted as impact. Jupiter's own
  `priceImpactPct` often reads 0 on prop-AMM routes.
- **Majors priced by coin.** Majors use CoinGecko's aggregated coin price, because one pool's on-chain price for
  wrapped SOL can sit a few tenths of a percent off.

Every screen that shows CoinGecko data carries **"Data by CoinGecko API"**. Without a key the app keeps working on
prices and history; a rejected or expired key drops to the public API automatically.

---

## Built with our partners

| Partner | Status | What we built |
|---|---|---|
| **Phoenix** | live, keyless | Perp protections with stop-loss and take-profit. In-app account opening (Phoenix co-signs) and margin deposit (the three deposit instructions are built in Python, because the REST API has no deposit builder). Funding, margin, leverage tiers and market hours in the ticket. Open perps as holdings. Flight builder code support |
| **Phantom** | live | Phantom first in connect. Protections sent by Phantom itself (`signAndSendTransaction`), so its simulation and safety checks review every one. Encrypted mobile deeplinks on phantom.com (connect, sign transaction, sign message). "Open in Phantom" links and a Phantom QR for shared protections. World (Predict tab) positions detected in the wallet |
| **Solflare** | live | Wallet adapter (extension, web wallet, MetaMask Snap). Encrypted mobile deeplinks. Stake accounts read as SOL. Act-tier alerts as Solflare notifications, with a signed, wallet-bound opt-in (ed25519, valid 10 minutes), rate limits and mute support |
| **Jupiter** | live, keyless | Prediction API (markets, unsigned orders, positions), Swap (trims, SOL→JupSOL staking), Price v3 and Tokens v2 |
| **World** | integrated, trading activates with partner key | Official Metadata, Order and Lander APIs. Markets with Solana outcome mints indexed next to Polymarket and Kalshi. Orders signed in the user's wallet and relayed to Lander through a guarded endpoint that accepts only messages our server built in the last 5 minutes. Positions as holdings, keyless on-chain detection of World tokens, platform-fee support |
| **Helius** | live | Mainnet RPC behind a whitelisted (17 methods), rate-paced relay |
| **CoinGecko** | live (Analyst plan) | Market-data layer: prices, history for every Solana token, on-chain pool liquidity for exit-liquidity risk and liquidity-aware trims ([details](#how-coingecko-api-is-used)) |

---

## The Rust engine

Everything Sidereon shows (the cone, the bad case, the plan, every what-if) comes from one Monte Carlo engine written
in Rust: [`engine/`](engine/).

```
                 ┌──────────────────────── engine/src/sim.rs ────────────────────────┐
 RiskModel ─► whatif.rs ─► Cholesky ─► Student-t mixing ─► copula events ─► jumps ─► W, drawdown, CE
                 └────────────────────────────────┬─────────────────────────────────┘
          PyO3 + rayon (server: all cores, GIL released)      wasm-bindgen (browser: 235 KB module)
```

### Design decisions

- **One crate, two targets.** The same source compiles to a PyO3 extension (abi3, CPython ≥ 3.12, multi-threaded with
  rayon, GIL released) and to a 235 KB WebAssembly module (`wasm32-unknown-unknown`, wasm-bindgen). The server and
  the browser run the same math.
- **Deterministic at any thread count.** Paths run in chunks of 2,048, each with its own Xoshiro256++ stream seeded by
  SplitMix64(seed, chunk). One thread or twelve, server or browser: the same seed gives the same numbers. Native and
  WASM percentiles agree to **2.9 × 10⁻¹¹ USD** on a $95k portfolio.
- **Common random numbers for free.** The plan, the best mix and "what changed since yesterday" compare *before* and
  *after* on identical paths, so a difference is the change, never simulation noise.
- **No OS entropy.** `rand` is built without `getrandom`; the engine only uses seeded streams, which is also what lets
  it build for `wasm32`.
- **Terminal simulation plus path risk.** The engine simulates the horizon value directly (no daily time steps), then
  estimates the drawdown from a Brownian-bridge minimum drawn on a *separate* stream (after a Xoshiro long jump), so
  adding path risk changes no terminal number.
- **Robust linear algebra.** The Cholesky factor survives semidefinite matrices: zero-variance assets get exact zero
  columns, and otherwise diagonal jitter grows tenfold from 10⁻¹⁰ until the factor exists.
- **Release profile tuned for speed:** `lto = "fat"`, `codegen-units = 1`, `opt-level = 3`, and `panic = "abort"`
  for WASM.
- **Instant what-ifs in the browser.** [`whatif.rs`](engine/src/whatif.rs) ports the server's model builder to Rust.
  The browser downloads the risk model once and rebuilds the inputs locally for any horizon, belief or odds override.
  While a slider moves, the path count adapts (down to 4,000) to hold about **8 ms per frame**, then snaps back to the
  full 20,000. That is roughly 120 full-portfolio re-simulations per second, with no network.
- **Graceful fallback.** If the extension is missing, the backend runs a chunked NumPy twin of the same spec, and
  `/api/health` reports which engine is live.

### The math

For a horizon $T$ (in years), holdings $V_i$, drifts $\mu_i$ and covariance $\Sigma = LL^\top$:

$$z = \sqrt{T}\,L\,n,\qquad n \sim \mathcal{N}(0, I)$$

**Fat tails without fake returns.** One chi-square draw per path gives a multivariate Student-t ($\nu \approx 6$,
fitted). Each asset uses a capped mixing scale $u_i = k_i \min(u, c_i)$, where $u = \sqrt{(\nu-2)/\chi^2_\nu}$ and
$c_i = \mathrm{clamp}(2/s_i, 1, 3)$, and $k_i$ is chosen so the variance is unchanged. The drift is corrected by
quadrature:

$$g_i = \exp\big(\mu_i T - \ln M_i + u_i z_i\big),\qquad M_i = \mathbb{E}\big[e^{u_i^2 s_i^2/2}\big]\quad\Rightarrow\quad \mathbb{E}[g_i] = e^{\mu_i T}\ \text{exactly}$$

The cap matters: an uncapped t-mixed log-normal has an *infinite* mean, so long-horizon forecasts would be driven by
a handful of extreme paths. With the cap, expected returns stay exact at every horizon.

**Prediction-market events as correlated jumps.** Event $k$, with market probability $p_k$, resolves YES when a
one-factor Gaussian copula says so. The loadings $\rho_k$ are fitted per category:

$$\text{YES}_k \iff \sqrt{\rho_k}\,M + \sqrt{1-\rho_k}\,\varepsilon_k < \Phi^{-1}(p_k)$$

Jumps are centred, so events add risk and never fake return:

$$J_i = \sum_k \big(\mathbb{1}[\text{YES}_k] - p_k\big)\,\delta_{ki},\qquad W = \sum_i V_i\, g_i\, \max(1 + J_i,\ 0.01)$$

Events that resolve after the horizon contribute only the information that arrives by then: their variance scales by
$\sqrt{1 - (1 - T/\tau)^{c}}$, with the arrival exponent $c$ fitted on resolved markets ($c = 3.66$ for crypto).

**Outputs of every run:** percentiles p1–p99, a 40-bin histogram, expected value, VaR95, CVaR95, P(loss > 10%),
P(gain), each event's share of the bad tail (CVaR contribution), P(20% drawdown), drawdown p95 and median,
P(recovery), and the CRRA certainty equivalent. Stop-loss and liquidation levels are supported as per-position exit
floors and caps.

### Benchmarks

Measured on a 12-thread Windows laptop, median of repeated runs, 90-day horizon, Student-t tails:

| Portfolio | Futures | Time |
|---|---:|---:|
| 10 holdings, 8 events | 20,000 | **3.5 ms** |
| 10 holdings, 8 events | 1,000,000 | **94 ms** |
| 10 holdings, 8 events | 5,000,000 | **642 ms** (7.8 M futures/s) |
| 50 holdings, 30 events | 20,000 | **14.6 ms** |
| 100 holdings, 50 events | 20,000 | **37.7 ms** |
| 100 holdings, 50 events | 1,000,000 | **1.19 s** (84 M holding-paths/s) |
| 10 holdings, 8 events, **in the browser** (WASM, one thread) | 20,000 | **8.6 ms** |
| 10 holdings, 8 events, **in the browser** (WASM, one thread) | 100,000 | **40.5 ms** |

Against a vectorised NumPy implementation of the same spec (10 holdings, 8 events), the Rust engine is 28x faster at
20,000 paths (3.8 ms vs 106.6 ms) and 12.5x faster at 1,000,000 (94 ms vs 1,181 ms).

```bash
cd backend && uv run --no-sync python ../engine/benches/bench.py    # Rust vs NumPy
node ../engine/tests/wasm_run.mjs --bench                           # WebAssembly
```

---

## The model

The engine is only as good as its inputs. Sidereon's come from a fitted, versioned **model pack**
([`backend/data/model_pack.json`](backend/data/model_pack.json): coefficients only, reproducible with
`scripts/fit_models.py`) plus live data. The full fit report is in
[`docs/research/quant/06-fit-report.md`](docs/research/quant/06-fit-report.md).

### Data

| Source | What | Span |
|---|---|---|
| Alpha Vantage | weekly adjusted closes: 10 factor ETFs and 9 single stocks | 1999–2026, up to 1,412 weeks each |
| Binance public archive | BTC, ETH, SOL, DOGE, XRP, ADA, AVAX, LINK | 2017–2026 |
| Cboe | VIX | 1990–2026, 9,331 days |
| US Treasury, Fed H.10 | 20-year yields, broad dollar index | 2020–2026 |
| Polymarket | resolved markets with daily price histories | 73,635 rows over 11,870 events; 4,331 markets categorised for event shocks |

### Volatility: GJR-GARCH per asset class, blended with VIX

$$\sigma_t^2 = \omega + \big(\alpha + \gamma\,\mathbb{1}[r_{t-1} < 0]\big)\,r_{t-1}^2 + \beta\,\sigma_{t-1}^2$$

| Class | α | γ (leverage) | β | Shock half-life | Long-run vol |
|---|---:|---:|---:|---:|---:|
| Single stocks | 0.046 | 0.071 | 0.897 | 32 weeks | 37% |
| Equity ETFs | 0.026 | 0.320 | 0.736 | 8.5 weeks | 21% |
| Bonds | 0.106 | 0.043 | 0.857 | 43 weeks | 11% |
| Commodities | 0.111 | 0 | 0.844 | 15 weeks | 28% |
| Crypto majors | 0.024 | 0 | 0.974 | 278 weeks | 76% |
| Crypto alts | 0.113 | 0 | 0.827 | 11 weeks | 104% |

Equity indices show the classic leverage effect: a down week adds about 13x more variance than an up week of the same
size. Crypto shows none. For equities the GARCH forecast is blended with VIX in log-variance. Fitted on 2000–2014 and
tested on 2015–2026 (8,047 asset-weeks), the blend cuts forecast loss (QLIKE) by **8.6%** against GARCH alone.

### Correlation and betas: a factor model with Bayesian shrinkage

Twelve factors (SPY, QQQ, IWM, EFA, TLT, HYG, GLD, UUP, USO, BTC, ETH, SOL) with an EWMA correlation (half-life
39 weeks, chosen out of sample). Each holding's betas are estimated live from its own history and shrunk toward its
class prior:

$$b = (X^\top X + 8S)^{-1}(X^\top y + 8S\,b_{\text{prior}})$$

The prior counts as 8 weeks of data. A brand-new token borrows its class's behaviour; after a year the holding's own
data dominates. With 8 weeks of history and no prior, the error is **2.3x** higher.

### Fat tails at every horizon

Returns standardised by the volatility *forecast* stay fat-tailed at every horizon: Student-t ν ≈ 5–6 from 1 week to
1 year (25,690 weekly observations), so the engine keeps realistic fat tails at every horizon, where simpler models
assume they fade.

### Events: what a market move does to a holding

Four estimators are combined by precision weighting, so no single source decides your number:
1. a **factor prior** from a hand-built economic graph (35 factors, 160 tickers, 23 Phoenix proxies);
2. a **mechanical price-level model** for "BTC above $X" markets;
3. **fitted event shocks**: factor returns regressed on signed probability changes across resolved markets, with
   two-way clustered standard errors (by event and by date);
4. a cached **LLM estimate** for events the data has never seen.

Events are linked across categories through fitted copula loadings (politics 0.11, tech 0.12, culture and other ~0.25).

### Matching: odds → holdings

Three retrievers are fused with Reciprocal Rank Fusion (k = 60): the factor graph (weight 1.5), BM25 and embeddings,
followed by a reranker. Relevance = 0.3·RRF + 0.5·factor strength + 0.2·exact entity match, blended 60/40 with the
reranker when it answers in time. Only links above a 0.2 relevance bar are kept, and every match shows its confidence.

### Decisions

**Risk aversion follows the portfolio, with no settings.** A $1k portfolio is a small slice of a person's total
wealth; a $1M one is most of it. One number drives every decision:

$$\gamma(W) = \mathrm{clip}\big(2 + \log_{10}(W / \$1\text{k}),\ 1.5,\ 5.5\big)$$

**Hedge size.** The cost-aware optimal fraction of the bad outcome to cover, under CRRA utility, depends on the price
paid including spread and fees ($c'$), the probability ($q$) and the dollar swing ($V|\Delta|$):

$$\theta^* = \mathrm{clip}\left(1 - \frac{W\,(c' - q)}{\gamma\, q\,(1-q)\, V|\Delta|},\ 0,\ 1\right)$$

Cheap protection against a large swing is bought in full; overpriced protection is skipped.

**Belief bets** use a Kelly fraction of $1/\gamma$ with a stake cap of $8\%/\gamma$.

**The plan** is a greedy stack of up to five small steps (trims, protections, rebalances). Each step is scored on the
same 20,000 common-random-number paths and kept only if it clears a materiality bar: the larger of 0.05% of the
portfolio and $10. A CVaR linear program (HiGHS) finds the best mix for gain at the same bad case.

### Validation: out-of-sample, no look-ahead

**The risk number users see is backtested with no look-ahead.** Volatility models and class priors are refit each year
on earlier data only, and the VIX blend uses data up to 2014 only. 95% VaR, 16 portfolios, 2015–2026:

| | Starting heuristic | Fitted model (shipped) |
|---|---|---|
| Weekly breach rate (target 5%), 8,510 portfolio-weeks | 4.34%, **rejected** (Kupiec p = 0.004) | **4.76%, passes** (p = 0.30) |
| 4-week horizon: portfolios passing Kupiec | 15 / 16 | **16 / 16** |
| Stress periods (COVID 2020, the 2022 sell-off): bad-case misses | baseline | **cut by 30–36%** |

**Prediction-market odds are validated as a risk input.** On 73,635 resolved price rows across 11,870 events, with a
time-split hold-out of 16,216 rows (from 30 June 2026 on), live market odds proved the best-calibrated probability
source available, so Sidereon feeds them straight into the engine. Every model and signal passes the same
out-of-sample gate before it ships.

---

## Architecture

```mermaid
flowchart LR
  subgraph Sources
    W[Wallets · brokers · exchanges · CSV]
    M[Polymarket · Kalshi · World]
    P[Yahoo · CoinGecko · Jupiter prices]
  end
  W --> PF[Portfolio service]
  M --> IX[Market index<br/>5-min refresh, 15 s quotes]
  P --> PF
  PF --> MA[Matching<br/>factor graph + BM25 + embeddings + rerank]
  IX --> MA
  MA --> IM[Impact model<br/>4 estimators, precision-weighted]
  IM --> RM[Risk model<br/>GARCH · factors · t-tails · copula]
  RM --> EN[Rust engine<br/>PyO3 + rayon]
  RM --> WA[Same engine in WASM<br/>in the browser]
  EN --> API[REST · MCP · Blinks]
  WA --> UI[Web app]
  API --> UI
  UI --> SOL[Solana: Jupiter · Phoenix · World · Memo receipts]
```

- **Backend:** FastAPI, Pydantic, SQLite, Redis or an in-memory TTL cache. The market index survives a venue outage:
  it keeps each venue's last markets and falls back to a disk snapshot.
- **Frontend:** React 19, TypeScript, Vite, Tailwind v4, shadcn/ui, zustand, Recharts, Solana wallet-adapter. The WASM
  engine warms up in idle time after first paint.
- **Latency engineering:** pooled keep-alive HTTP clients, background refresh loops, a risk model cached for
  5 minutes, and slow dependencies (embeddings, reranker) that finish in the background so the UI never waits on them.

---

## AI-native: your analyst, in any AI

The in-app analyst (Claude with tool use, plus web search and fetch) answers questions such as "What's my biggest risk
this month?" with numbers from the engine, not guesses. The same tools are exposed as an **MCP server**:

```bash
claude mcp add --transport http sidereon https://sidereon.xyz/mcp
```

**20 tools:** `get_portfolio`, `get_event_risks`, `get_holding_events`, `search_markets`, `get_market`,
`simulate_portfolio`, `get_for_you`, `get_allocation_suggestions`, `quote_hedge`, `analyze_belief`, `get_plan`,
`whats_changed`, `get_brief`, `get_protection_link`, `list_autopilot_rules`, `create_autopilot_rule`,
`delete_autopilot_rule`, `get_notifications`, `get_exit_liquidity`, `verify_receipt`.

**4 prompts:** risk check-up, what-if, test my view, protect me. Details: [docs/MCP.md](docs/MCP.md).

---

## Security and trust

- **Non-custodial.** The server only builds *unsigned* transactions, and no server-side keypair exists. Every
  signature happens in the user's wallet.
- **Phantom simulates every protection** before you sign, because protections go through `signAndSendTransaction`.
- **Read-only keys, encrypted at rest** (Fernet). The RPC relay whitelists 17 methods.
- **Authenticated inbound messages.** The Solflare alert opt-in is a signed, wallet-bound message valid for
  10 minutes, and WhatsApp webhooks are signature-checked.
- **Never trades on its own.** Autopilot prepares tickets and alerts; you sign.
- **Transparent by default.** Every match shows its confidence and every number shows where it came from.

---

## Run it locally

Requirements: Python 3.12 + [uv](https://docs.astral.sh/uv/), Node 20+ + pnpm, and Rust 1.90+ (optional, for the
fast engine).

```bash
cp .env.example .env          # every key is optional; features without a key say so
                              # COINGECKO_API_KEY unlocks on-chain pool data (exit liquidity)
./dev.sh                      # backend :8000 + frontend :5173

# or separately
cd backend && uv sync && uv run uvicorn app.main:app --port 8000
cd frontend && pnpm install && pnpm dev

# Rust engine (otherwise the NumPy fallback); re-run after any `uv sync`
cd backend && uv run maturin develop --release -m ../engine/Cargo.toml
# WebAssembly engine for the browser
cd engine && ./build_wasm.sh
```

Open http://localhost:5173 and pick a demo portfolio, or connect a wallet. Production deployment:
[docs/DEPLOY.md](docs/DEPLOY.md).

**Tests (677):**

```bash
cd backend && uv run --no-sync pytest                  # 620 backend tests
cd backend && uv run --no-sync pytest ../engine/tests  # 35 engine tests: native vs NumPy, native vs WASM
cd engine && cargo test                                # 22 Rust unit tests
```

---

## Repository

```
engine/      Rust Monte Carlo engine: sim.rs (model), whatif.rs (browser model builder), lib.rs (PyO3), wasm.rs
backend/     FastAPI: connectors, market index, matching, impact, quant, Solana venues, Blinks, receipts, AI, MCP
  data/      model_pack.json (fitted coefficients), factors.yaml (economic factor graph)
  scripts/   model fitting and backtests
frontend/    React app and landing page; src/wasm holds the compiled engine
docs/        product, architecture, MCP, deployment, research and fit reports, screenshots
```

---

## Where this goes

Sidereon starts as a free app for investors. The engine underneath is a general **event-exposure layer**: give it any
portfolio and it returns which live events move it, by how much, and what protects it.

- **For people:** a calm, always-on analyst in every wallet. It speaks up only when something matters, and protection
  is one tap away.
- **For AI agents:** event risk as a tool call. Any assistant or trading agent can ask "what could hurt this
  portfolio?" over MCP.
- **For funds, wealth apps and fintechs:** crowd-priced stress tests and an event-exposure feed over REST, with
  on-chain receipts as an audit trail of what risk was known, and when.
- **For Solana venues:** a new kind of order flow: protections bought by stock and crypto holders who were never
  prediction-market or perp traders. Every routed protection can earn a venue-sanctioned fee (Phoenix builder codes
  and World platform fees are already implemented), while the app stays free and open source.

**Next:** World execution live with the partner key; close-or-roll when an event resolves; hosted API keys for teams;
a public holding→market matching benchmark; regime-aware volatility; more tokenized-stock issuers; and
batch receipt verification for auditors.

---

## Built during the hackathon

Everything was built from scratch during the Solana *Perps & Prediction Markets* and CoinGecko × Superteam *Long Tail*
hackathons (December 2026, first commit 5 December): the engine, the models and backtests, the connectors, the Solana
integrations, the CoinGecko market-data layer, the AI layer and the app.

**Open-source components:** FastAPI, Pydantic, NumPy, SciPy (HiGHS), rank-bm25, CCXT, PyO3, rayon, rand_xoshiro,
wasm-bindgen, React, Vite, Tailwind CSS, shadcn/ui, Radix, zustand, Recharts, Solana wallet-adapter, @solana/web3.js,
tweetnacl, the Anthropic and OpenAI SDKs, and the MCP Python SDK.

**Data:** the Polymarket, Kalshi, World, Jupiter, Phoenix, Yahoo, CoinGecko and Helius APIs at runtime; Alpha
Vantage, the Binance public archive, Cboe, the US Treasury and Fed H.10 for model fitting. Only fitted coefficients
are published, never raw venue data.

MIT licensed. *Not investment advice.*
