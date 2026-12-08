# Sidereon: hedge what you hold with Solana prediction markets and perps

Sidereon maps what you hold (stocks, xStocks, SOL, perps, bets) to the live prediction markets that price the events able to hurt it, shows what each outcome costs you in dollars, and sizes a protection you sign in Phantom or Solflare. New use of prediction markets: crowd-priced insurance for what you already own. Non-custodial, MIT, on mainnet; REST, 19 MCP tools and Blinks open it to any wallet or agent.

> "9% chance China moves on Taiwan by 2027. That would cost you $13,752. $1,175 of YES pays $13,050. [Sign in Phantom]" (demo user Maya: NVDA at her broker, NVDAx and SOL in Phantom; live odds, modelled impact). If it happens, YES covers 86% net of its cost.

**Demo:** https://sidereon.xyz (no sign-up) · **Mainnet proof:** https://solscan.io/account/4SFZGRCtJZFYQrJKmsFR1RryB8zHM2ZvvzgQSVm4gfYY · **Video:** https://drive.google.com/file/d/15wxtpi-LREv_Q6kEugquc02M-8de4rqV/view · **Code:** https://github.com/londrwus/sidereon · **MCP:** `claude mcp add --transport http sidereon https://sidereon.xyz/mcp`

## Problem
Prediction markets traded $147.7B in Nov 2026 (Artemis), but they serve bettors, not hedgers: risk is listed by event, not by holding. Holders of Nvidia, SOL or tokenized stocks (held by 2.2M Solana addresses: Crowdfund Insider) learn about export bans, rate moves or hacks after the fall. Odds apps show events; portfolio apps show holdings; none connects the two to a hedge you can sign. Sidereon does: one connect, no settings, plain words, one signature per protection.

**Demand:** 25+ retail investors, Solana and prediction-market traders and finance pros replied to outreach; several tried the demo and wanted it for their own portfolios.

## Holding → hedge → proof, on mainnet
**Check it in 2 min:** demo → Maya → Protect → sign. Mainnet wallet holds 2 Jupiter Prediction hedges, a Phoenix perp hedge (account, margin, order), 2 Jupiter swaps and a Memo receipt you can re-check at sidereon.xyz/app/verify.
1. **Connect** (read-only) Phantom/Solflare (NVDAx counts as Nvidia, staked SOL as SOL), any Solana/EVM/BTC address, brokers, exchanges, bets and perps.
2. **Foresee:** each holding matched across 5,000+ live World, Polymarket and Kalshi markets, with your $ if YES and if NO.
3. **Simulate** 20k futures with market-priced event jumps. Drag any odds: it redraws instantly, in-browser.
4. **Protect:** World or Jupiter Prediction outcome token, Phoenix short with stop-loss, or Jupiter Swap trim. Auto-sized net of fees, landed on mainnet, skipped if overpriced.
5. **Prove:** a tamper-proof risk receipt on Solana anyone can check; share as Blink or QR.

Daily risk brief; agents prep, only you sign.

## Why Solana
- Remove Solana and Sidereon is a read-only dashboard: xStock holdings, hedges, coverage, receipts and Blinks are all Solana.
- One wallet holds the stock (NVDAx), its hedge (outcome token or Phoenix short) and the proof; coverage is read on-chain, not from our database.
- ~$0.0004 fees and ~1 s confirmation make a $5 hedge viable, even as a broker-only investor's first Solana tx.
- Blinks and Solana Pay put a protection in a post or QR; SPL Memo stamps receipts.

## Partners
- **Phoenix:** built for stock holders new to perps: each NVDA, SPY or gold exposure becomes a 2x isolated short with stop-loss/take-profit and funding shown; open perps offset the stock.
- **Phantom:** each protection is simulated and sent via signAndSendTransaction; deeplinks and QR for mobile.
- **Solflare:** signs any protection too; risk alerts as wallet notifications; extension, web, Snap.
- **World:** up to 400 live Solana markets matched to holdings; Order API orders you sign, landed via Lander.
- **Jupiter:** Prediction buys Polymarket outcomes on Solana; Swap trims (on-chain).

## Execution
- One Rust engine, server and browser (235 KB WASM): 20k paths in 3.5 ms (server), 8.6 ms (browser).
- Weekly 95% loss limit, fitted on stocks since 1999 and crypto since 2017, tested with no look-ahead on 8,510 portfolio-weeks: exceeded in 4.76% of weeks vs 5% expected, a pass (Kupiec p = 0.30; backend/scripts/quant_fit/backtest.py); losses still cluster (independence p = 0.02); our first heuristic failed.
- Raw odds held up: no fitted fix beat them on 16,216 held-out Polymarket rows.
- Event impacts fitted on 4,331 resolved markets: a Republican win (0→100%) moved SPY +2.0% (SE 0.8), SOL +6.3% (SE 3.0).
- 684 tests. The server builds only unsigned, slippage-capped transactions; broker keys are read-only, Fernet-encrypted at rest.

## Business
Revenue: per-hedge fees coded, off until launch (Phoenix builder code, World fee) plus paid API for wallets, fintechs and funds; the free app is distribution. Revenue grows with dollars protected. First market: the 2.2M Solana addresses holding tokenized stocks.

## Built from scratch in this hackathon
Everything, from zero: Rust engine, models, connectors, Solana integrations, app. Not investment advice.
