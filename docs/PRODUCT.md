# Sidereon — Product, Pitch & Judging Plan

## One-liner
**Know what’s coming for your portfolio.** Sidereon connects your brokerage and crypto accounts to live prediction
markets, so you see the real odds of every event that could move your money — and hedge it in one tap on Solana.

## The problem (in plain words)
Most people who invest can’t follow the news that moves their money. They own Nvidia, Bitcoin, an index fund — and
find out about export bans, rate decisions or exchange hacks after the price has already moved. Meanwhile prediction
markets (Polymarket, Kalshi, Solana-native venues) already put a real-money price on exactly those events, and those
prices are well calibrated (Polymarket Brier ≈ 0.08 a week before close vs 0.19 for a naive base rate — see
research/03-methodology.md). Nobody translates those odds into *“what does this mean for my portfolio?”*

- DataNode does this for institutions only (API, no consumer UI).
- Volaren is a consumer portfolio agent without prediction markets.
- Prediction-market dashboards show odds, not your exposure.

**Sidereon = DataNode’s engine × Volaren’s experience × Solana execution.**

## Who it is for
| Persona | Situation | What Sidereon gives them |
|---|---|---|
| **Maya, 29, part-time investor** (primary) | Trading 212 + Phantom; BTC, SOL, NVDA, TSLA, an index fund. No time for news. | One screen: “31% chance of chip export limits — would cost you $1,410. A $651 hedge covers it.” |
| **Daniel, 34, crypto native** | Lives in Solflare, holds SOL/JUP/stablecoins, trades perps. | Hack/depeg/ETF odds mapped to his wallet, Phoenix perp hedges, risk receipts on-chain. |
| **Priya, risk analyst at a $400M fund** (B2B) | Hand-written stress scenarios, stale probabilities. | Event-exposure API + crowd-priced stress tests + alerts + audit trail. |
| **Tom, 61, retiree** | Index funds, worried about recession. | Plain-English daily brief: “Recession odds rose from 18% to 24% this week. Your downside in that future: −$9,800.” |

## Features (hackathon scope)
1. **Connect** — Solana wallet (Phantom/Solflare via Wallet Standard), any address watch-only, Trading 212 API key,
   CSV import (Trading 212 / IBKR / CoinMarketCap / Coinbase formats), manual, demo portfolio.
2. **Foresee** — every holding matched to live markets (factor graph + BM25 + embeddings + rerank), each event shown
   as *if YES / if NO / swing / probability-weighted*, with venue, volume and confidence.
3. **Simulate** — 10,000+ futures per click (Rust engine: correlated fat-tailed diffusion + event jumps with
   market-priced probabilities). VaR, CVaR, chance of −10%, event contribution to the bad tail.
4. **What-if** — drag any event’s probability; the distribution updates live.
5. **Ask** — type a belief in plain words → matched markets → “The market says 18%, you say likely” → what it means for
   your holdings, EV per $1, a Kelly-capped stake.
6. **Act on Solana** — three automatic protections, one signature each: outcome tokens via Jupiter Prediction
   (Polymarket-backed), perps via Phoenix (52 US equities + SPY/QQQ/TLT/gold + crypto), and **trim** (sell part of a
   Solana-held position, e.g. NVDAx, into USDC via Jupiter Swap). Shareable as a **Blink**; sign on phone via **Solana Pay** QR.
   A **coverage meter** reads your real on-chain positions: “2 of 3 top risks protected”.
7. **Risk receipts** — a hash of your risk snapshot stamped on Solana with a memo tx, plus a public verify page that
   re-reads it from the chain and recomputes the hash.
8. **AI-native** — in-app analyst (Claude Haiku with tool use over the same engine) + an MCP server so Claude,
   ChatGPT, Cursor can ask about your portfolio’s event risk.
9. **For teams** — the same REST/MCP endpoints are the B2B product (event-exposure feed).

## Every portfolio gets its own lens (no settings)
Sidereon reads the portfolio and decides what to lead with (`GET /api/foryou`, docs/ARCHITECTURE.md "For you"):

| Portfolio | Risk style | What leads |
|---|---|---|
| **Sam, $1.2k**, SOL + JUP + one NVDAx + a Tesla fraction | Growth (gamma 2) | Upside: events that would lift his coins, small boosts (up to 4% of the portfolio), idle SOL -> staking yield. Protection only when it is nearly free. |
| **Lena, $100k**, stocks and ETFs at IBKR, no crypto | Balanced (gamma 4) | Protection plan first (Phoenix perps / outcome tokens), then upside. |
| **Maya, $128k**, mixed brokers + wallets + a few bets | Balanced (gamma 4) | Plan, upside, her bets, idle SOL. |
| **Kai, $2.5k**, a Polymarket book + USDC | Growth | His bets: payout if right, fair vs market odds, hold / even / sell, what settles this week. |
| **A $2M portfolio** | Protect (gamma 5+) | Keeping what you have: bad case and protection first, no boosts. |

Why size sets the risk style: a $1k portfolio is a small part of a person's total wealth (savings plus future
earnings), so they rationally take more risk with it and care about gains; a $1M portfolio is most of someone's wealth.
One number (relative risk aversion, `quant.risk_gamma`) drives every model, so hedge sizes, "act / watch / quiet",
the plan and bet sizes all agree. Demo: `POST /api/portfolio/demo?persona=starter|stocks|predictions|maya`.

## Category fit (what judges should see)
**Entered in: Infrastructure** (risk dashboards, data and analytics; risk receipts touch settlement).
**Second choice: Consumer**, if a second category is allowed.

Pitch line: *prediction markets as a risk-data layer for every portfolio.*

| Category | Fit | Why |
|---|---|---|
| **Infrastructure** | **Strong** | Core = odds → holdings matching, Rust simulation, what-ifs, risk receipts on Solana. |
| Consumer | Medium | Plain-language, visual app for long-term investors; MCP puts it inside Claude/ChatGPT/Cursor. No social/copy trading. |
| Prediction markets | Medium | We *use* markets in a new way, but build no market design, AMM, oracle or market-creation tool. |
| Trading | Medium-weak | AI analyst + MCP fit "agents", but the app is deliberately not a terminal and never trades on its own. |
| Perpetuals | Weak | Phoenix perps are only a protection instrument; no perp DEX, margin engine or liquidations. |

What to lead with in the demo and write-up, in order:
1. **Data layer**: every holding matched to live Polymarket/Kalshi odds, with dollar impact per outcome.
2. **Risk engine**: 10,000+ futures per click (Rust), what-if sliders, which events drive the bad tail.
3. **Access**: REST + MCP endpoints (the same tools the in-app analyst uses) = the B2B event-exposure feed.
4. **Solana close**: one-signature protection (Jupiter Prediction / Phoenix) and risk receipts as verifiable records.

Don't pitch it as a trading terminal, a perp venue or a new market design: judges in those categories expect protocol work.

## Why it belongs on Solana (judging criterion #3)
**The whole loop lives on Solana: your stocks, the odds, the protection, the proof and the sharing.**

| Step | What happens | On Solana |
|---|---|---|
| **Hold** | Your wallet is the account. Tokenized stocks (xStocks such as NVDAx, SPYx) count as real stock positions, next to SOL, liquid-staking tokens and SPL tokens. | Phantom/Solflare, Helius RPC + DAS, 20 verified xStock mints (matched by issuer, not ticker) |
| **Know** | Every holding is matched to live event odds, including the Polymarket-backed markets Jupiter lists on Solana. | Jupiter Prediction markets |
| **Protect** | Three automatic protections, each one signature: buy the outcome token, short the perp, or **trim** part of a Solana-held position into USDC. | Jupiter Prediction, Phoenix perps, Jupiter Swap |
| **Check** | The coverage meter reads what you actually hold on-chain: “2 of 3 top risks protected”, bad case before and after. | Jupiter Prediction + Phoenix positions read by wallet |
| **Prove** | A risk receipt is stamped with a memo transaction. A public page re-reads it from the chain, recomputes the hash and shows ✓ with the on-chain time. Anyone with the receipt file can verify without us. | SPL Memo, block time as the timestamp |
| **Share** | Any protection becomes a **Blink**: people see “Chip export limits · 44% · Protect $25” in a post and sign it in their wallet without opening Sidereon. The same link is a **Solana Pay** QR to sign on a phone. | Solana Actions/Blinks, Solana Pay transaction requests |

**Why it can only work here**
- A $5–$50 protection only makes sense when the fee is under $0.001 and it settles in under a second. On most chains the fee would be bigger than the protection.
- Stocks, event odds, perps and swaps sit on one chain with one wallet. A Trading 212 Nvidia position, or NVDAx in Phantom, is protected with the same signature.
- Blinks and Solana Pay turn a risk alert into a one-tap action anywhere: an X post, a phone, an Autopilot alert.
- Receipts are public, timestamped and nearly free, so a risk team can prove what risk it saw and when.

**Remove Solana and what breaks:** the wallet login, xStock holdings, all three protections, the coverage meter, receipts and Blinks. What is left is a read-only dashboard.

## How we score on each judging question
| Judge asks | Our answer | Proof in demo |
|---|---|---|
| Real user & problem? | Maya can’t track news; markets already price her risks. | Persona, onboarding in < 1 min |
| Working end-to-end demo? | Live Polymarket + Kalshi data → real portfolio → real simulation → real unsigned Solana txs → signed in wallet. | Live screen recording |
| Why Solana? | Cheap, instant hedges where outcome tokens and equity perps coexist; wallet-as-login; receipts. | Hedge ticket → Phantom signature → explorer |
| Execution quality? | Rust engine, typed contract, caching, tests, premium design, MCP. | Speed counters (“20,000 futures in ~4 ms”, “Ran just now in 7.9 ms” in the browser) |

## Judge personas (we review the product through each)
- **Solana Foundation PM** — “Would normal people use this? Is Solana essential, not decorative?”
- **Phoenix (perps) judge** — “Is perp hedging real and correctly sized? Does it bring volume to Phoenix?”
- **Solflare (wallet) judge** — “Is wallet connect smooth, does it work with Solflare, are signing flows clear and safe?”
- **World judge** — “Is there a human/identity angle? (optional World ID ‘verified human’ for risk receipts/teams)”
- **Skeptical quant** — “Are the numbers defensible? Calibration, impact estimation, not overfit.”
- **Non-technical retail user** — “Do I understand every screen in 5 seconds?”

## Business model
- B2C: free (1 portfolio, daily brief); Pro $12/mo (alerts, unlimited what-ifs, more accounts); hedge routing fee
  share with venues.
- B2B: event-exposure API & MCP seats for funds, wealth managers, fintech apps (per-seat + usage).

## 3-minute demo script (video)
1. (0:00) Landing hero → “Know what’s coming for your portfolio.” Click *Open app*.
2. (0:15) Connect Phantom (or demo Maya). Holdings appear, incl. **NVDAx with an “on Solana” tag**: her stocks already live on Solana.
3. (0:30) “Events that move you”: chip export limits 31% → NVDA −11.4%. Futures histogram: 20,000 paths in ~4 ms (8.6 ms in the browser).
4. (0:50) Open the event → drag probability 31% → 80% → bad tail grows live.
5. (1:10) Protect: coverage meter “0 of 3 protected” → ticket with three options (outcome token, Phoenix short, **sell part of NVDAx**) → *Sign with Phantom* → explorer link → meter turns “1 of 3”.
6. (1:45) **Share as Blink** → the dial.to card a friend could sign from a post; **Sign on phone** → Solana Pay QR scanned in Phantom mobile.
7. (2:10) Stamp a risk receipt → open the **verify link** → green ✓ with on-chain time.
8. (2:30) Chat: “What’s my biggest risk this month?” — tool calls visible. Developers: `claude mcp add sidereon …`.
9. (2:50) Close on “The whole loop lives on Solana.”
