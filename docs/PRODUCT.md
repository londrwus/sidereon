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
6. **Act on Solana** — hedge tickets: outcome tokens via Jupiter Prediction (Polymarket-backed), perps via Phoenix
   (52 US equities + SPY/QQQ/TLT/gold + crypto), sized so the bad outcome stops hurting; “cents per $1 of protection”.
7. **Risk receipts** — a hash of your risk snapshot stamped on Solana with a memo tx (devnet) — a verifiable record.
8. **AI-native** — in-app analyst (Claude Haiku with tool use over the same engine) + an MCP server so Claude,
   ChatGPT, Cursor can ask about your portfolio’s event risk.
9. **For teams** — the same REST/MCP endpoints are the B2B product (event-exposure feed).

## Why it belongs on Solana (judging criterion #3)
- Hedging only makes sense if it is cheap and instant: Solana fees < $0.001 and ~400ms blocks make a $5–$50 hedge
  for a retail portfolio viable. On most chains the fee would exceed the hedge.
- Solana is where tokenized prediction outcomes (Jupiter Prediction) and equity perps (Phoenix) live **together** —
  so a Trading 212 Nvidia position can be hedged from a Phantom wallet in one signature.
- Wallets are identity: no signup, connect Phantom/Solflare and your on-chain holdings are the first data source.
- On-chain risk receipts: verifiable, timestamped proof of what risk you saw and when.

## How we score on each judging question
| Judge asks | Our answer | Proof in demo |
|---|---|---|
| Real user & problem? | Maya can’t track news; markets already price her risks. | Persona, onboarding in < 1 min |
| Working end-to-end demo? | Live Polymarket + Kalshi data → real portfolio → real simulation → real unsigned Solana txs → signed in wallet. | Live screen recording |
| Why Solana? | Cheap, instant hedges where outcome tokens and equity perps coexist; wallet-as-login; receipts. | Hedge ticket → Phantom signature → explorer |
| Execution quality? | Rust engine, typed contract, caching, tests, premium design, MCP. | Speed counters (“10,000 futures in 38ms”) |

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
2. (0:15) Connect Phantom (or demo Maya). Holdings from wallet + Trading 212 appear; net worth counts up.
3. (0:35) “Events that move you”: chip export limits 31% → NVDA −11.4%. Futures histogram: 10,000 paths in ~40ms.
4. (1:00) Open the event → drag probability 31% → 80% → bad tail grows live. “That’s what the crowd’s odds mean for you.”
5. (1:25) Ask: “I think AI chip stocks crash before summer” → market says 18%, you say likely → EV, stake.
6. (1:50) Hedge: coverage 50% → unhedged vs hedged bars → *Sign with Phantom* → explorer link. Phoenix NVDA short option.
7. (2:20) Stamp a risk receipt on Solana (memo tx). Then chat: “What’s my biggest risk this month?” — tool calls visible.
8. (2:40) Developers: `claude mcp add sidereon …` — same engine inside Claude. Close on “Stay ready for what comes next.”
