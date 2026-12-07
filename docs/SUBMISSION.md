# Sidereon: the risk layer between prediction markets and everything people own

**Prediction markets now put a live price on the world's events: $147.7 billion traded in November 2026 alone, ten
times more than a year earlier.** Yet almost none of that information reaches the people whose money those events
move. Someone holding Nvidia, an index fund and some SOL learns about an export ban from the price chart, after the fall.

**Sidereon connects the two.** It reads what you hold (stocks, tokenized stocks, crypto, bets and perps), finds the
live markets that price the events able to hurt it, and shows what each outcome does to *your* money. Then it sizes a
protection that pays you if the bad thing happens: an outcome token, a perp short or a trim. You sign it in Phantom or
Solflare, on Solana.

> **"9% chance China moves on Taiwan by 2027. That would cost you $13,752. $1,175 of YES pays $13,050 if it happens.
> [Sign in Phantom]"** (the demo portfolio "Maya", live odds on 7 Dec 2026)

<img src="screenshots/today.jpg" alt="Sidereon Today: net worth with a 90-day forecast cone priced by live odds, the plan and the best deals" width="960">

| | |
|---|---|
| **Live demo** | https://sidereon.xyz: pick a demo portfolio or connect Phantom or Solflare. No sign-up. |
| **Video (3 min)** | `<VIDEO_URL>` |
| **Code (MIT)** | https://github.com/londrwus/sidereon (full history in the [commit log](https://github.com/londrwus/sidereon/commits/main)) |
| **Use it from any AI** | `claude mcp add --transport http sidereon https://sidereon.xyz/mcp` (19 tools, 4 prompts) |
| **Category** | Infrastructure: prediction markets as a risk-data layer, with a consumer app as its first client |
| **Partners integrated** | Phantom · Solflare · Phoenix · World · Jupiter · Helius |
| **Built during the hackathon** | The whole product: engine, models, connectors, Solana integrations and app. Open-source libraries are listed at the end |

## Form answers (copy-paste)

| Field | Answer |
|---|---|
| **Name** | Sidereon |
| **Tagline** | Know what's coming for your portfolio. |
| **One-liner** | Prediction markets as a risk layer for every portfolio: live odds turned into dollar impact and one-signature protection on Solana. |
| **Short description** | Prediction markets price the events that move your money, but nobody translates them into your portfolio. Sidereon reads your wallets and brokers, matches every holding to live Polymarket, Kalshi and World odds, simulates 20,000 futures in 4 ms with a Rust engine, and sizes a protection (Jupiter outcome token, Phoenix perp short or Jupiter trim) that you sign in Phantom or Solflare. Coverage is read on chain, risk receipts are stamped on Solana, and the whole engine is an API and MCP server. |
| **Problem** | $12 trillion of stocks sits in self-directed accounts, and Solana now holds $1.2 billion of tokenized stocks. Their owners face event risk (export bans, rate moves, wars, hacks) with no way to see it in dollars or protect against it. Prediction markets already price those events, but they are organised by event, not by holding, and built for bettors, not for owners. |
| **Solution** | One loop, automatic and proportionate: connect, foresee (each holding's dollar result if YES or NO), simulate (bad case and what drives it), protect (sized, one signature), prove (on-chain coverage and receipts). No settings: one risk-aversion number set by portfolio size drives every decision. |
| **Why Solana** | Your tokenized stock, the outcome token that protects it and the equity perp that hedges it sit in one wallet under one signature, and a $5–$50 protection only makes sense when fees are a fraction of a cent. Blinks and Solana Pay turn an alert into a one-tap protection anywhere. Remove Solana and only a read-only dashboard is left. |
| **Technical depth** | Rust Monte Carlo engine (PyO3 + rayon, and the same code in the browser as 235 KB of WebAssembly; native and browser agree to 3e-11 USD). Holding-to-market matching by a factor graph, BM25 and embeddings fused with RRF and reranked. Risk model fitted on 27 years of data and 73,635 resolved Polymarket rows, VaR backtest passing on 8,510 portfolio-weeks. 677 automated tests. |
| **Business model** | Free, open-source app as the distribution engine. Revenue from venue-sanctioned routing fees on protections (Phoenix Flight builder codes and World platform fees, both implemented) and a paid event-exposure API for wallets, wealth apps and funds. |
| **What's next** | World execution live, a drop-in "Risk" component and API for wallets and xStock issuers, protection bundles for a holding's top risks, and demand-driven requests for markets that do not exist yet. |

## Judges' summary

| Question | Evidence |
|---|---|
| **Real user, real problem** | Long-term holders learn about export bans, rate moves and hacks after the price moves, even though prediction markets priced the event days earlier. Sidereon turns the odds into "what it costs *you*" and "what protects you", in under a minute, for free. |
| **Working end to end** | Holdings → live odds → dollar impact → 20,000-path simulation → a sized protection → a real mainnet transaction signed in the user's wallet → on-chain coverage check → receipt verified on chain. Proof links below. Live at sidereon.xyz. |
| **Why Solana** | Tokenized stocks, outcome tokens, equity perps and swaps live in one wallet. A protection is one signature for a fraction of a cent. Remove Solana and only a read-only dashboard is left. |
| **Execution** | A Rust engine that also runs in the browser via WebAssembly (20k futures in 3.8 ms on the server, 8.6 ms in the browser), a risk model backtested over 8,510 portfolio-weeks, 677 automated tests, 6 partner integrations, non-custodial by design. |
| **Ambition** | Not a dashboard: the missing demand side of prediction markets. Every protection is a non-speculative order from someone who owns the risk, the order flow that turns betting markets into risk-transfer markets (Section 0). |

### Proof on Solana mainnet

| Action | Transaction |
|---|---|
| Outcome-token protection (Jupiter Prediction) | `<SOLSCAN_JUP>` |
| Perp protection: open account and NVDA short with stop-loss (Phoenix) | `<SOLSCAN_PHOENIX>` |
| Trim NVDAx → USDC (Jupiter Swap) | `<SOLSCAN_TRIM>` |
| Risk receipt (SPL Memo) and its public verify page | `<SOLSCAN_RECEIPT>` · `https://sidereon.xyz/app/verify/<sig>` |

---

## 0. Why this matters: prediction markets are missing their hedgers

Every mature risk market has two sides: people who want exposure and people who want to get rid of it. Insurance,
futures and options all grew up when hedgers arrived. Prediction markets have the first side and not yet the second.

| | |
|---|---|
| **The prices exist** | Prediction markets traded a record **$147.7 billion in November 2026**, up from $14.9 billion in November 2025 ([Artemis via Cryptopolitan](https://www.cryptopolitan.com/prediction-markets-november-monthly-volume-record/)). |
| **They are built for bettors** | About **70% of Kalshi's November volume was multi-leg combo bets** ([NEXTPredict](https://nextpredict.io/market-news/industry/kalshi-november-volume-tops-124bn/)): entertainment, not risk transfer. |
| **The owners are elsewhere** | Self-directed investors hold about **$12 trillion** of US equities ([Goldman Sachs via Investing.com](https://za.investing.com/news/stock-market-news/retail-investors-hold-equity-assets-equal-to-10-of-us-market-cap-goldman-4281061)). Tokenized stocks on Solana passed **$1.22 billion**, nearly doubling in a month ([crypto.news](https://crypto.news/solana-tokenized-equities-reach-1-22-billion-as-stock-offerings-expand/)), held by about 2.2 million addresses. |

The odds that could protect those holdings are already trading. What is missing is the translation layer: which
events move *this* portfolio, by how many dollars, and which instrument pays off when they happen. **Sidereon is that
layer.** Each protection it sizes is an order from someone who owns the underlying risk, which is exactly the flow that
deepens a market and makes its odds more useful to everyone else.

*Illustration, not a forecast:* if 1% of Solana's 2.2 million tokenized-stock holders protected $500 a quarter, that
would be **$44 million a year of new, non-speculative order flow** into Jupiter Prediction, Phoenix and World, from
people who were never prediction-market or perp traders.

## What we shipped in four days

| | |
|---|---|
| **16** read-only connectors | Phantom and Solflare, any Solana, EVM or Bitcoin address, 5 brokers, 5 exchanges, Polymarket, Jupiter Prediction and Phoenix positions, CSV |
| **5,000** live markets | Polymarket and Kalshi (plus World), refreshed every 5 minutes, matched to holdings with dollar impact |
| **3.8 ms** | 20,000 correlated, fat-tailed futures with market-priced event jumps (Rust); **8.6 ms** in the browser (WASM) |
| **3** protection types, **3** venues | Outcome tokens (Jupiter Prediction), perp shorts with stop-loss (Phoenix), trims (Jupiter Swap), sized automatically |
| **6** partner integrations | Phantom, Solflare, Phoenix, World, Jupiter, Helius (Section 4) |
| **76** REST endpoints, **19** MCP tools | The same engine for the app, for AI assistants and for risk teams |
| **8,510** portfolio-weeks | VaR backtest with no look-ahead: 4.76% weekly breaches against a 5% target (Kupiec p = 0.30) |
| **677** automated tests | 620 backend, 35 engine parity (native vs NumPy vs WASM), 22 Rust unit tests |
| **On Solana** | Blinks, Solana Pay QR, on-chain coverage meter, SPL Memo risk receipts with a public verifier, Solflare notifications |

## The product in screens

<table>
  <tr>
    <td width="50%" valign="top"><img src="screenshots/future.jpg" alt="Future: 20,000 simulated futures and what drives the bad tail"><br><b>Simulate.</b> The cone, the biggest risk in dollars, where it hits and which events drive the bad tail.</td>
    <td width="50%" valign="top"><img src="screenshots/protect.jpg" alt="Protect: coverage meter and protections across Jupiter and Phoenix"><br><b>Protect.</b> Coverage 0% → 49% with two protections; pay $1,175, get $13,050 if it happens.</td>
  </tr>
  <tr>
    <td valign="top"><img src="screenshots/ask-answer.jpg" alt="Ask: if the Fed cuts in January you would gain about $1,927"><br><b>Ask.</b> A belief in plain words, priced on your holdings, with the market's odds next to yours.</td>
    <td valign="top"><img src="screenshots/plan.jpg" alt="Plan: five moves make the bad case $2,794 smaller"><br><b>Plan.</b> Five small moves, each scored on the same 20,000 paths, signed together.</td>
  </tr>
</table>

<img src="screenshots/exposure-map.jpg" alt="Exposure map: each holding's move if each event happens" width="960">

---

## 1. The user and the problem

Maya, 29, holds Nvidia at her broker, NVDAx and SOL in Phantom, some BTC and an index fund. She has no time for news.
When chip export limits hit the headlines she learns about them from the price chart, after the fall.

Yet prediction markets priced that risk days before. They now trade at scale (about **$44–50 billion in 2025** per
[Keyrock/Dune](https://www.tokenpost.com/news/insights/19580) and [PredictionIndex](https://www.odaily.news/en/post/5208620)),
and on resolved markets their odds are well calibrated: our own refit on 73,635 resolved Polymarket price rows could not
beat the raw odds out of sample (Section 5.3). The odds exist, but they are organised by event, while investors think
in holdings. To use them, Maya would have to:
1. know which events matter to each holding,
2. find the markets that price them,
3. work out what each outcome does to her portfolio,
4. find an instrument that pays off in the bad case, and size it.

Institutions do this by hand with scenario decks. Retail holders don't do it at all. **Sidereon does all four steps
automatically, in under a minute, for free.**

**Who it is for first.** Solana holders of tokenized stocks (about **2.2 million addresses**,
[Crowdfund Insider, Dec 2026](https://www.crowdfundinsider.com/2026/12/326745-solana-sol-tokenized-stocks-hit-2-2m-holders-as-xstocks-volume-surges-to-11b/))
and the Phantom and Solflare users who already hold SOL, tokens and prediction positions. Their stocks, their odds and
their protections are all on Solana. The risk view works for anyone, anywhere. Protections follow each venue's own
eligibility rules (several restrict US persons), and Sidereon never bypasses them.

The second user is Daniel, a Solana native with SOL, JUP and perps. Hack, depeg and ETF odds are mapped to his wallet,
and alerts arrive inside Solflare.

---

## 2. The product: one question, answered end to end

**"What does this event do to *my* money, and how do I protect it in one tap?"**

1. **Connect.** Phantom or Solflare: NVDAx and the other 20 verified xStock mints count as the real stock (matched by
   issuer, not ticker), and stake accounts count as SOL. Also any Solana, EVM or Bitcoin address (watch-only), five
   brokers (Trading 212, IBKR, Alpaca, Tradier, eToro), five exchanges (Binance, Coinbase, Kraken, OKX, Bybit), open
   Polymarket, Jupiter Prediction and Phoenix positions, CSV or manual entry. That is 16 read-only connectors.
2. **Foresee.** Every holding is matched to live markets. Each event shows **your dollar result if YES, if NO, and the
   swing**, plus venue, volume and match confidence. A calm tier system (act / watch / quiet) means most days say
   "nothing urgent". We designed against alarmism.
3. **Simulate.** 20,000 correlated, fat-tailed futures with each event as a market-priced jump. You see the 30, 90 and
   365-day cone, the bad case, and **which events drive the bad tail**. Drag an event's odds ("what if you're right?")
   and the cone redraws live in the browser.
4. **Protect.** Sidereon proposes at most a few small steps and sizes each one so the bad outcome stops hurting:
   - **outcome token** (Jupiter Prediction): pays out if the event happens; your upside stays intact;
   - **perp short** (Phoenix: US equities, indices, gold, Treasuries, crypto): with stop-loss built in;
   - **trim** (Jupiter Swap): sell part of a Solana-held position into USDC.

   Each protection is one signature once the venue account exists (Phoenix asks for one extra signature the first
   time, to open the account). The ticket shows cost, payout, the bad case before and after, and the venue's rules.
5. **Check and prove.** The coverage meter reads your on-chain positions ("2 of 3 top risks protected"). A risk receipt
   puts a hash of your risk snapshot in an SPL Memo, and anyone can verify it on a public page. Any protection can be
   shared as a Blink or signed on a phone with a Solana Pay QR code.

**No settings.** One number, risk aversion, set by portfolio size, drives hedge sizes, alerts and the plan, so they
always agree. A $1.2k portfolio leans toward growth; a $2M one leans toward protection. No questionnaire.

**In your AI, too.** The same engine powers an in-app analyst (Claude with tool use) and an MCP server, so "What's my
biggest risk this month?" works in Claude, ChatGPT or Cursor: `claude mcp add --transport http sidereon https://sidereon.xyz/mcp`.

---

## 3. Why Solana

| Step | On Solana |
|---|---|
| **Hold**: the wallet is the account; xStocks count as stock | Phantom, Solflare, Helius RPC |
| **Know**: holdings matched to the markets Jupiter lists on Solana and to World's native Solana markets | Jupiter Prediction, World |
| **Protect**: outcome token, perp short or trim, one signature each | Jupiter Prediction, Phoenix, Jupiter Swap |
| **Check**: the coverage meter reads positions by wallet | Jupiter Prediction and Phoenix position reads |
| **Prove**: risk receipts anyone can verify without our server | SPL Memo, block time as the timestamp |
| **Share**: a protection becomes a Blink or a Solana Pay QR | Solana Actions, Solana Pay |

**What only Solana gives us:**
- **Everything in one wallet.** NVDAx, the outcome token that protects it and the Phoenix NVDA perp sit in the same
  wallet. Nowhere else does a tokenized stock live next to deep event markets and equity perps under one signature.
- **Small protections pay off.** A $5–$50 protection is worth buying when the fee is a fraction of a cent and
  settlement takes under a second.
- **Distribution.** Blinks and Solana Pay turn an alert into a one-tap action in a post, on a phone or in a wallet
  notification.

**Remove Solana and what breaks:** the wallet login, xStock holdings, all three protections, the coverage meter,
receipts and Blinks.

---

## 4. Partner integrations

| Partner | Status | What we built |
|---|---|---|
| **Phoenix** | **Live, keyless** | Perp protections with stop-loss and take-profit. In-app onboarding (open account with Phoenix co-signing, then deposit margin). Funding, margin and market hours shown in the ticket. Open Phoenix perps join the portfolio, so a short offsets the stock. Flight builder code supported (`services/venues/phoenix.py`) |
| **Phantom** | **Live** | Phantom first in connect. Protections are sent by Phantom itself (`signAndSendTransaction`), so Phantom's transaction simulation and safety checks review every protection. Mobile deeplinks on phantom.com (encrypted connect, sign transaction, sign message), so phone users sign without leaving their browser. "Open in Phantom" links and a Phantom QR that opens a shared protection inside Phantom. Outside the US, Phantom's Predict tab runs on World markets ([Phantom help](https://help.phantom.com/hc/en-us/articles/47187740851731-Trade-predictions-in-Phantom)), and Sidereon detects those positions in the wallet |
| **Solflare** | **Live** | Wallet adapter (extension, web wallet, Snap) and an encrypted mobile deeplink adapter. Stake accounts read as SOL. Act-tier alerts as Solflare notifications with a signed, wallet-bound opt-in, rate-limited and mutable in Solflare (`services/notify_solflare.py`) |
| **Jupiter** | **Live, keyless** | Prediction API (markets, unsigned orders, positions), Swap (trims, SOL→JupSOL), Price and Tokens |
| **World** | **Built, switched on with the World API key (requested)** | The official Metadata, Order and Lander APIs. Markets with Solana outcome mints are indexed next to Polymarket and Kalshi. Orders are signed in the user's wallet and relayed to Lander through a guarded server endpoint. Positions become holdings. Without the key, World tokens in a wallet are still detected on chain |
| **Helius** | **Live** | Mainnet RPC behind a whitelisted, rate-paced relay |

---

## 5. Execution: the technical depth

### 5.1 One Rust engine, on the server and in the browser
`engine/` is a Monte Carlo engine in Rust. The backend calls it through PyO3 (multi-threaded with rayon, GIL released).
The browser runs the same code compiled to a 235 KB WebAssembly module.

- **Model.** Correlated log-normal diffusion with **multivariate Student-t fat tails**. A variance-preserving cap and an
  exact drift correction keep expected returns honest; an uncapped t-mixed log-normal has an infinite mean.
  Prediction-market events are **binary jumps joined by a one-factor Gaussian copula**, with fitted per-category
  loadings, and centred so they add risk, never fake return. Each path also gives the max drawdown (a Brownian-bridge
  estimate), the chance of recovery, and a CRRA certainty equivalent.
- **Deterministic everywhere.** Xoshiro256++ streams per 2,048-path chunk give identical results on any thread count,
  natively or in WASM. Native and browser percentiles agree to **2.9e-11 USD** on a $95k portfolio (measured; parity
  tests in the suite).
- **Speed** (10 assets, 8 events, 90 days, 12-thread laptop; `engine/benches/bench.py`):

| Futures | Rust, all cores | Vectorised NumPy reference |
|---:|---:|---:|
| 20,000 | **3.8 ms** | 106.6 ms |
| 100,000 | **14.0 ms** | 248.9 ms |
| 1,000,000 | **94.2 ms** | 1,180.9 ms |
| 20,000 in the browser (WASM, single thread) | **8.6 ms** median | n/a |

- **Instant what-ifs.** `whatif.rs` ports the server's model builder to Rust. The browser fetches the risk model once
  and rebuilds the simulation locally for any horizon or odds. While a slider moves, the path count adapts to hold
  about 8 ms per frame, then snaps back to the full 20,000.

### 5.2 Odds → holdings
- **Market index:** up to 5,000 Polymarket and Kalshi markets (plus World with the key), refreshed every 5 minutes,
  with live quotes cached for 15 seconds.
- **Matching:** three retrievers fused with Reciprocal Rank Fusion, then a reranker. They are a hand-built economic
  factor graph (35 factors, 160 tickers, 23 Phoenix proxies), BM25 and embeddings. Weak links are dropped, and every
  match shows its confidence.
- **Impact:** four estimators combined by precision weighting: a factor prior, a mechanical price-level model for "BTC
  above $X" markets, fitted event shocks, and a cached LLM estimate. No single source decides the number.

### 5.3 Fitted, backtested, and pruned
The model pack (`backend/data/model_pack.json`, coefficients only; re-run with `scripts/fit_models.py`) is fitted on
weekly equities and ETFs (1999–2026), crypto (2017–2026), VIX, Treasury and dollar data, and **73,635 resolved
Polymarket price rows over 11,870 events**. It holds GJR-GARCH volatility per asset class with a VIX blend, ridge factor
betas, fat-tail degrees of freedom by horizon and event shocks.

**The risk number users see is backtested** (95% VaR, 16 portfolios, 2015–2026, Kupiec unconditional-coverage test):

| | Starting heuristic | Fitted model (shipped) |
|---|---|---|
| Weekly breach rate (target 5%), 8,510 portfolio-weeks | 4.34%, **rejected** (p = 0.004) | **4.76%, passes** (p = 0.30) |
| 4-week horizon: portfolios passing | 15 / 16 | **16 / 16** |
| COVID 2020 breach rate | 9.02% | **6.36%** |
| 2022 breach rate | 12.38% | **7.93%** |

No look-ahead: volatility models and class priors are refit each year on data before that year, and the VIX blend
is fitted on data up to 2014 only. What still fails, we say: 2022 breaches too often even after fitting
(p = 0.0003), weekly breaches cluster (Christoffersen p = 0.017), and 2023–26 is conservative (3.55%). The next model
version targets regime shifts.

**Ships only what survives out of sample.** Recalibrating market odds did not beat the raw odds on a time-split
hold-out (16,216 rows from 30 Jun 2026 on), so Sidereon uses market odds as they are. Our own fair-value model for
BTC/ETH/SOL price ladders gets only 5–23% weight against the market price in a fitted stack. A carry signal that lost money out of sample was switched off.

### 5.4 Decisions, not dashboards
Protection sizes come from a closed-form optimal hedge ratio under CRRA utility, using price, odds, spread and the
holding's sensitivity. The plan is a greedy stack of small steps, each scored on 20,000 common-random-number paths and
kept only if it clears a materiality bar. "What changed since yesterday" uses the same common random numbers, so a
change in the forecast is traced to the event that caused it, not to simulation noise.

### 5.5 Engineering
- **Non-custodial.** The server only builds unsigned transactions; every signature happens in the user's wallet.
  Broker keys are read-only and encrypted at rest (Fernet). The RPC relay whitelists 17 methods.
- **Graceful degradation.** No Rust: NumPy fallback. No LLM key: rule-based answers. No Redis: in-memory cache. No
  partner key: the feature says so instead of faking data.
- **Tests:** 620 backend tests (connectors, venues, Blinks, receipts, MCP, quant; 10.8k lines), 35 engine tests
  (native vs NumPy reference and native vs WASM) and 22 Rust unit tests.
- **Stack:** Rust (PyO3, rayon, wasm-bindgen) · Python 3.12 / FastAPI · React 19 / TypeScript / Vite / Solana
  wallet-adapter · Claude tool use · MCP.

---

## 6. From app to infrastructure: where this goes

The app is the first client of an **event-exposure layer**: "which live events move this portfolio, by how much, and
what protects it?" It is already served three ways from one engine:
1. the web app (desktop and mobile, opens inside Phantom and Solflare),
2. the MCP server (19 tools, 4 prompts), so Claude, ChatGPT or Cursor can answer "what's my biggest risk?",
3. 76 REST endpoints for wallets, fintech apps and risk teams.

### Who gains

| Partner | What Sidereon brings them |
|---|---|
| **Phoenix** | Hedge flow from stock and ETF holders who have never traded a perp: every NVDA, SPY or gold exposure becomes a sized short with stop-loss, tagged with a Flight builder code |
| **Jupiter** | Outcome-token demand from people protecting holdings, not betting; trims and staking routed through Swap |
| **World** | Its Solana-native markets shown next to Polymarket and Kalshi wherever they match a holding, with orders relayed to Lander and a platform fee per protection |
| **Phantom and Solflare** | A reason to open the wallet every day: what is coming for what you hold, a protection you sign without leaving the wallet, alerts as Solflare notifications |
| **xStock issuers** | Each tokenized stock gets its own live event exposure, the research layer a broker would provide |

### Roadmap

| When | What |
|---|---|
| **Next 30 days** | World execution live with the partner key; hosted API keys for teams; a close-or-roll flow when an event resolves or its odds fall; a labelled holding→market benchmark (NDCG and recall) published with the code |
| **Next 90 days** | A drop-in **Risk component and Solana Action** that any wallet or xStock page can embed in a few lines; a public **event-beta dataset** (how each of the top 500 assets moves per event category), refreshed weekly |
| **Next 12 months** | **Protection bundles**: one signature that covers a holding's top risks across outcome tokens and perps. **Requests for markets**: when holders need protection on an event no venue lists, Sidereon aggregates that demand and brings it to venues as a market request with size behind it |

For a fund, crowd-priced stress tests and on-chain receipts become an audit trail of what risk it saw, and when.

### Business model

- **Free and open source for people.** The app is the distribution: wallets, wallet notifications, Blinks in posts and
  AI assistants through MCP all lead to it.
- **Routing fees** on protections, only where venues sanction them: Phoenix Flight builder codes and World platform
  fees are both implemented today.
- **Paid event-exposure API** for wallets, wealth apps, fintechs and funds: per-call and per-seat.
- **For the ecosystem:** every protection is a new, non-speculative order from a stock or crypto holder who was not a
  prediction-market or perp trader before.

---

## 7. Honest limits

- Prediction markets cover big, liquid events well and niche risks poorly. Sidereon shows volume and confidence next
  to every match and drops weak ones.
- A protection pays on the event, not on your exact loss (basis risk). The ticket shows the payout next to the modelled
  loss so you can see the gap.
- Impact estimates are models. We show the inputs and backtest the risk numbers.
- Venue minimums, market hours and eligibility rules apply. Sidereon is not investment advice and never trades on its
  own: you sign every action.

## 8. Open-source components and data

FastAPI, Pydantic, NumPy, SciPy (HiGHS), rank-bm25, CCXT, PyO3, rayon, rand_xoshiro, wasm-bindgen, React, Vite,
Tailwind CSS, shadcn/ui, Radix, zustand, Recharts, Solana wallet-adapter, @solana/web3.js, tweetnacl, the Anthropic and
OpenAI SDKs, and the MCP Python SDK. Live data comes from the Polymarket, Kalshi, World, Jupiter, Phoenix, Yahoo,
CoinGecko and Helius APIs. Model fitting used Alpha Vantage, the Binance public archive, Cboe VIX, US Treasury and
Fed H.10 data. Only fitted coefficients are published, never raw venue data.

*Not investment advice. Probabilities come from third-party markets and can be wrong.*
