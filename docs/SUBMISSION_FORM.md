# Sidereon: a protect button for event risk

Sidereon reads what you hold (stocks, xStocks, crypto, bets, perps), finds the live prediction markets that price the events able to hurt it, shows what each outcome costs *you*, and sizes a protection you sign in Phantom or Solflare on Solana.

> "9% chance China moves on Taiwan by 2027. That would cost you $13,752. $1,175 of YES pays $13,050. [Sign in Phantom]"

**Demo:** https://sidereon.xyz (no sign-up) · **Video:** <VIDEO_URL> · **Code (MIT):** https://github.com/londrwus/sidereon · **[Full write-up](https://github.com/londrwus/sidereon/blob/main/docs/SUBMISSION.md)**

## User and problem
Investors learn about export bans, rate moves and hacks from the price chart, after the fall. Prediction markets ($44–50B traded in 2025) priced those events days earlier, but they list them by event, not by holding. No tool turns the odds into "what this costs me and what protects me". First users: Solana's [~2.2M tokenized-stock holders](https://www.crowdfundinsider.com/2026/12/326745-solana-sol-tokenized-stocks-hit-2-2m-holders-as-xstocks-volume-surges-to-11b/) and Phantom/Solflare users, whose stocks, odds and protections already live on Solana.

## End to end, live
1. **Connect**: Phantom/Solflare (NVDAx counts as Nvidia), Solana/EVM/BTC addresses, 5 brokers, 5 exchanges, prediction and perp positions: 16 read-only connectors.
2. **Foresee**: each holding matched to up to 5,000 live Polymarket/Kalshi markets (factor graph + BM25 + embeddings + rerank), with your $ if YES and if NO.
3. **Simulate**: 20,000 fat-tailed futures with market-priced event jumps. Drag any odds and the forecast redraws live in the browser.
4. **Protect**: if the event trades on Solana, its outcome token via Jupiter Prediction; otherwise a Phoenix perp short with stop-loss or a Jupiter Swap trim. Auto-sized, one signature, non-custodial.
5. **Prove**: on-chain coverage meter, SPL Memo risk receipts with a public verifier, Blinks and Solana Pay to share.

Mainnet proof: [Jupiter](<SOLSCAN_JUP>) · [Phoenix](<SOLSCAN_PHOENIX>) · [trim](<SOLSCAN_TRIM>) · [receipt](<SOLSCAN_RECEIPT>)

## Why Solana
NVDAx, the outcome token that protects it and the Phoenix NVDA perp sit in one wallet under one signature. A $5–50 protection is only worth buying with sub-cent fees and sub-second settlement. Blinks turn an alert into a one-tap action. Remove Solana and only a read-only dashboard is left.

## Partners
- **Phoenix**: perp protections, in-app onboarding, builder code
- **Phantom**: first in connect, protections sent by Phantom (its simulation stays in the loop), mobile deeplinks, Open in Phantom, Predict-tab (World) positions
- **Solflare**: adapter, deeplinks, wallet notifications
- **Jupiter**: Prediction, Swap, Price
- **World**: integrated via World's Order API and Lander; trading activates with the partner key
- **Helius**: RPC

## Execution
- Rust Monte Carlo engine (PyO3 + rayon), also compiled to WASM: 20k futures in 3.8 ms on the server, 8.6 ms in the browser, 1M in 94 ms. Native and WASM agree to 3e-11 USD.
- Risk model fitted on 27 years of market data and 73,635 resolved Polymarket rows. Weekly 95% VaR backtested with no look-ahead over 8,510 portfolio-weeks: 4.76% breaches (Kupiec p = 0.30, pass). Market odds validated as the best-calibrated input on a time-split hold-out; every signal passes an out-of-sample gate.
- Closed-form CRRA hedge sizing. One risk-aversion number set by portfolio size, so no knobs.
- MCP server (19 tools) and 76 REST endpoints: the same engine as an event-exposure API for AI assistants and risk teams.
- 677 tests. The server builds only unsigned transactions; broker keys are encrypted at rest.

## Business
Free and open source. Routed protections earn venue fees (Phoenix builder codes and World platform fees, both implemented). A hosted event-exposure feed for funds and fintechs. Every protection is new, non-speculative flow for Solana venues.

## Built in this hackathon
All of it: engine, models, connectors, Solana integrations and app. Open-source libraries are listed in the repo.

*Every ticket shows the bad case before and after; you sign every action. Not investment advice.*
