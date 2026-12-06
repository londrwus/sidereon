# Sidereon — hackathon submission

**Track:** Solana Perps & Prediction Markets · **Category:** Infrastructure (risk dashboards, data and analytics)
· **Second choice:** Consumer · **Tagline:** Know what’s coming for your portfolio.

## Short description (≤ 280 chars)
Sidereon connects your brokerage and crypto accounts to live prediction markets. See the odds of every event that
could move your money, what each outcome would cost you, and hedge it in one signature on Solana.

## Long description
Most investors find out about rate decisions, export bans or exchange hacks only after the price has moved. Prediction
markets already put real-money odds on those events, but nobody translates the odds into “what does this mean for *my*
portfolio?”.

Sidereon does that translation:
1. **Connect.** A Phantom or Solflare wallet (tokenized stocks like NVDAx count as stock), any Solana address (watch-only), a Trading 212 API key, CSV exports (IBKR,
   Trading 212, CoinMarketCap, Coinbase), manual entry, or the demo portfolio.
2. **Foresee.** Each holding is matched to live Polymarket, Kalshi and **World** markets (World settles natively on Solana). Matching combines a factor graph, BM25,
   embeddings and a reranker. Every event shows the dollar result if it resolves YES, if it resolves NO, and the swing.
3. **Simulate.** A Rust Monte Carlo engine runs 10–20k futures per click in a few milliseconds. It models correlated
   fat-tailed price moves plus event jumps whose probabilities come from the markets. Outputs are value at risk (VaR),
   CVaR, the chance of losing 10%, and which events drive the bad tail. Drag any event’s probability and the
   distribution updates live.
4. **Ask.** Type a belief in plain words. Sidereon finds the markets that price it, shows how far your view is from the
   crowd’s, and works out what acting on it means for your holdings (a stake capped at quarter-Kelly).
5. **Protect on Solana.** Three protections are sized automatically so the bad outcome stops hurting, and each is
   signed in your own wallet:
   - outcome tokens through the Jupiter Prediction API (Polymarket-backed markets) or World (native Solana markets,
     paid in USDC, sent through World's Lander);
   - equity, index and crypto perps on Phoenix;
   - **trim**: sell part of a Solana-held position (an xStock such as NVDAx, SOL or another token) into USDC via Jupiter Swap.
   Any protection can be shared as a **Blink** or signed on a phone with a **Solana Pay** QR code. A **coverage meter**
   reads the Jupiter and Phoenix positions you actually hold and shows how many of your top risks are protected.
6. **Risk receipts.** A SHA-256 hash of your risk snapshot is written on Solana in an SPL Memo transaction. A public
   verify page re-reads the memo from the chain, recomputes the hash and shows the on-chain time; anyone holding the
   receipt file can verify it without our server.
7. **AI-native.** An in-app analyst (Claude, with tool use over the same engine) and an MCP server at `/mcp`, so
   Claude, ChatGPT or Cursor can ask about your event risk.

## Why Solana
**The whole loop lives on Solana: your stocks, the odds, the protection, the proof and the sharing.**

| Step | What happens | On Solana |
|---|---|---|
| **Hold** | Your wallet is the account. Tokenized stocks (xStocks such as NVDAx, SPYx) count as real stock positions, next to SOL, liquid-staking tokens and SPL tokens. | Phantom/Solflare, Helius RPC + DAS, 20 verified xStock mints (matched by issuer, not ticker) |
| **Know** | Every holding is matched to live event odds, including World's native Solana markets and the Polymarket-backed markets Jupiter lists. | World, Jupiter Prediction markets |
| **Protect** | Three automatic protections, each one signature: buy the outcome token, short the perp, or **trim** part of a Solana-held position into USDC. | World / Jupiter Prediction, Phoenix perps, Jupiter Swap |
| **Check** | The coverage meter reads what you actually hold on-chain: “2 of 3 top risks protected”, bad case before and after. | Jupiter Prediction + Phoenix positions read by wallet |
| **Prove** | A risk receipt is stamped with a memo transaction. A public page re-reads it from the chain, recomputes the hash and shows ✓ with the on-chain time. Anyone with the receipt file can verify without us. | SPL Memo, block time as the timestamp |
| **Share** | Any protection becomes a **Blink**: people see “Chip export limits · 44% · Protect $25” in a post and sign it in their wallet without opening Sidereon. The same link is a **Solana Pay** QR to sign on a phone. | Solana Actions/Blinks, Solana Pay transaction requests |

**Why it can only work here**
- A $5–$50 protection only makes sense when the fee is under $0.001 and it settles in under a second. On most chains the fee would be bigger than the protection.
- Stocks, event odds, perps and swaps sit on one chain with one wallet. A Trading 212 Nvidia position, or NVDAx in Phantom, is protected with the same signature.
- Blinks and Solana Pay turn a risk alert into a one-tap action anywhere: an X post, a phone, an Autopilot alert.
- Receipts are public, timestamped and nearly free, so a risk team can prove what risk it saw and when.

**Remove Solana and what breaks:** the wallet login, xStock holdings, all three protections, the coverage meter, receipts and Blinks. What is left is a read-only dashboard.

## Who it is for
- **Retail investors:** Maya, 29, holds a Trading 212 account and a Phantom wallet.
- **Crypto natives:** Daniel, who lives in Solflare and trades perps.
- **Risk teams:** Priya at a $400M fund. The same REST and MCP endpoints serve as an event-exposure feed for her.

Details are in [PRODUCT.md](PRODUCT.md).

## What is real vs. what needs a funded wallet
| Piece | Status |
|---|---|
| Market data (Polymarket Gamma/CLOB, Kalshi) | Live, refreshed in the background, cached (Redis or in-memory) |
| World (world.xyz) | Official Metadata, Order and Lander APIs: markets with Solana outcome mints, protection orders signed in the user's wallet and forwarded to Lander server-side, wallet positions as holdings. Needs `WORLD_API_KEY` (requested); without it World tokens already in a wallet are detected keyless from chain data and shown unpriced, and World trading shows "switches on soon" |
| Prices (Yahoo, CoinGecko, Jupiter Price) | Live |
| Portfolio import: wallet, address, CSV, manual, Trading 212 | Working (Trading 212 needs the user’s API key) |
| Impact estimates, simulation, allocation, belief matching | Working; Rust engine with a NumPy fallback |
| Jupiter Prediction hedge transactions | Real unsigned transactions are built from the live API. Signing and execution need a funded mainnet wallet (minimum order $5) |
| Phoenix perp hedges | Real order instructions from the Phoenix API, with automatic stop-loss/take-profit, funding cost, margin and market-hours in the quote. In-app onboarding: one signature opens the Phoenix account (Phoenix co-signs; the wallet pays ~0.028 SOL rent), one more moves USDC margin in. Open Phoenix perps of a connected wallet join the portfolio (a short offsets the stock). Execution needs SOL and USDC in the wallet |
| Trim via Jupiter Swap | Real unsigned swap transactions from the live Jupiter API, sized to the on-chain balance. Signing needs a mainnet wallet holding the token |
| xStocks (tokenized stocks) | Live: 20 verified mints read from the wallet via Helius, priced by Jupiter, matched like the underlying share |
| Blinks / Solana Pay | Live Actions endpoints returning real unsigned Jupiter transactions. Unfurling on X needs a public URL and Dialect registration |
| Coverage meter | Live reads of Jupiter Prediction and Phoenix positions for any wallet |
| Risk receipts | SPL Memo transactions plus a public on-chain verify page and per-wallet receipt history |
| AI analyst and MCP | Working with an Anthropic key; rule-based fallbacks when no key is set |
| Solflare | Wallet adapter (extension, web wallet, MetaMask Snap), phone deeplinks (browse; connect + sign over the encrypted deeplink protocol), native stake accounts as SOL. Act-tier alerts inside Solflare need `SOLFLARE_NOTIFY_KEY` from Solflare's notification dashboard |

## Tech
- **Frontend:** Vite, React 19, TypeScript, Tailwind v4, shadcn/ui, zustand, Recharts, Solana wallet-adapter (Wallet Standard).
- **Backend:** FastAPI, SQLite, Redis or in-memory cache, Pydantic, Anthropic Claude Haiku, OpenAI embeddings, Voyage
  rerank, MCP Python SDK.
- **Engine:** Rust (PyO3 + rayon).

See [ARCHITECTURE.md](ARCHITECTURE.md).

## Demo
The 3-minute script is in [PRODUCT.md](PRODUCT.md#3-minute-demo-script-video). Run it locally with `./dev.sh`, then open
http://localhost:5173.

*Not investment advice. Probabilities come from third-party markets and can be wrong.*
