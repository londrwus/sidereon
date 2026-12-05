# Sidereon — hackathon submission

**Track:** Solana Perps & Prediction Markets · **Tagline:** Know what’s coming for your portfolio.

## Short description (≤ 280 chars)
Sidereon connects your brokerage and crypto accounts to live prediction markets. See the odds of every event that
could move your money, what each outcome would cost you, and hedge it in one signature on Solana.

## Long description
Most investors find out about rate decisions, export bans or exchange hacks only after the price has moved. Prediction
markets already put real-money odds on those events, but nobody translates the odds into “what does this mean for *my*
portfolio?”.

Sidereon does that translation:
1. **Connect.** A Phantom or Solflare wallet, any Solana address (watch-only), a Trading 212 API key, CSV exports (IBKR,
   Trading 212, CoinMarketCap, Coinbase), manual entry, or the demo portfolio.
2. **Foresee.** Each holding is matched to live Polymarket and Kalshi markets. Matching combines a factor graph, BM25,
   embeddings and a reranker. Every event shows the dollar result if it resolves YES, if it resolves NO, and the swing.
3. **Simulate.** A Rust Monte Carlo engine runs 10–20k futures per click in a few milliseconds. It models correlated
   fat-tailed price moves plus event jumps whose probabilities come from the markets. Outputs are value at risk (VaR),
   CVaR, the chance of losing 10%, and which events drive the bad tail. Drag any event’s probability and the
   distribution updates live.
4. **Ask.** Type a belief in plain words. Sidereon finds the markets that price it, shows how far your view is from the
   crowd’s, and works out what acting on it means for your holdings (a stake capped at quarter-Kelly).
5. **Hedge on Solana.** Two kinds of hedge are sized so that the bad outcome stops hurting, and each is signed in your
   own wallet:
   - outcome tokens through the Jupiter Prediction API (Polymarket-backed markets);
   - equity, index and crypto perps on Phoenix.
6. **Risk receipts.** A SHA-256 hash of your risk snapshot is written on Solana in an SPL Memo transaction, giving
   verifiable proof of what risk you saw and when.
7. **AI-native.** An in-app analyst (Claude, with tool use over the same engine) and an MCP server at `/mcp`, so
   Claude, ChatGPT or Cursor can ask about your event risk.

## Why Solana
- A $5–$50 hedge on a retail portfolio only makes sense when fees are under $0.001 and settlement takes seconds.
- Outcome tokens (Jupiter Prediction) and equity perps (Phoenix) both live on Solana. A Trading 212 Nvidia position
  can therefore be hedged from a Phantom wallet.
- The wallet is the login: no signup, and on-chain holdings are the first data source.
- Memo receipts give a cheap, public, timestamped audit trail. For the B2B persona this is a compliance feature.

## Who it is for
- **Retail investors:** Maya, 29, holds a Trading 212 account and a Phantom wallet.
- **Crypto natives:** Daniel, who lives in Solflare and trades perps.
- **Risk teams:** Priya at a $400M fund. The same REST and MCP endpoints serve as an event-exposure feed for her.

Details are in [PRODUCT.md](PRODUCT.md).

## What is real vs. what needs a funded wallet
| Piece | Status |
|---|---|
| Market data (Polymarket Gamma/CLOB, Kalshi) | Live, refreshed in the background, cached (Redis or in-memory) |
| Prices (Yahoo, CoinGecko, Jupiter Price) | Live |
| Portfolio import: wallet, address, CSV, manual, Trading 212 | Working (Trading 212 needs the user’s API key) |
| Impact estimates, simulation, allocation, belief matching | Working; Rust engine with a NumPy fallback |
| Jupiter Prediction hedge transactions | Real unsigned transactions are built from the live API. Signing and execution need a funded mainnet wallet (minimum order $5) |
| Phoenix perp hedges | Real order instructions are built from the Phoenix API. Execution needs a funded Phoenix account |
| Risk receipts | SPL Memo transactions on devnet, with an in-app airdrop button |
| AI analyst and MCP | Working with an Anthropic key; rule-based fallbacks when no key is set |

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
