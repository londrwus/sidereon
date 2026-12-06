# Sidereon

**Know what’s coming for your portfolio.**

Sidereon connects your brokerage and crypto accounts to live prediction markets. You see the real odds of every
event that could move your money, what each outcome would cost you, and you can hedge it in one tap on Solana.

Built for the Solana *Perps & Prediction Markets* hackathon (Dec 2026), **Infrastructure** category
(risk dashboards, data and analytics). See [docs/PRODUCT.md](docs/PRODUCT.md#category-fit-what-judges-should-see).

## What it does
- **Connect**: Phantom/Solflare wallet (incl. tokenized stocks such as NVDAx), any Solana address (watch-only), Trading 212 API, CSV exports (Trading 212, IBKR, CoinMarketCap, Coinbase), manual holdings, or a demo portfolio.
- **Foresee**: every holding is matched to live Polymarket and Kalshi markets. Each event shows what happens to you if it resolves YES, if it resolves NO, the swing in dollars, the venue, volume and confidence.
- **Simulate**: 10,000+ futures per click on a Rust engine (correlated fat-tailed diffusion plus event jumps priced by the markets). Shows VaR, CVaR, the chance of losing 10%, and which events drive the bad tail.
- **What-if**: drag an event’s probability and watch your outcome distribution change live.
- **Ask**: type a belief in plain words. Sidereon compares the market’s odds with yours and shows what acting on it means for your holdings.
- **Protect on Solana**: outcome tokens via Jupiter Prediction, equity, index and crypto perps via Phoenix, or trim a Solana-held position (xStocks like NVDAx, SOL) into USDC via Jupiter Swap, sized so the bad outcome stops hurting. Signed in your own wallet; shareable as a Blink or signed on a phone with a Solana Pay QR.
- **Coverage meter**: reads the Jupiter and Phoenix positions you hold on-chain and shows which top risks are protected.
- **Risk receipts**: a hash of your risk snapshot stamped on Solana with a memo transaction, verifiable on a public page.
- **AI-native**: an in-app analyst (Claude with tool use) and an MCP server, so Claude, ChatGPT or Cursor can query your event risk.

## Run locally (no Docker)
Requirements: Python 3.12 + [uv](https://docs.astral.sh/uv/), Node 20+ + pnpm, Rust (optional, for the fast engine).

```bash
cp .env.example .env              # add keys (all optional; the app degrades gracefully)
./dev.sh                          # backend :8000 + frontend :5173
# or separately:
cd backend && uv sync && uv run uvicorn app.main:app --port 8000
cd frontend && pnpm install && pnpm dev
# optional Rust engine (otherwise NumPy fallback):
cd backend && uv run maturin develop --release -m ../engine/Cargo.toml
```
Open http://localhost:5173. Redis is optional (`REDIS_URL`); without it an in-memory cache is used.

## Architecture
See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (API contract), [docs/PRODUCT.md](docs/PRODUCT.md) (pitch,
personas, demo script), [docs/MCP.md](docs/MCP.md) and the research in [docs/research/](docs/research/).

```
frontend/  Vite · React · Tailwind v4 · shadcn/ui · zustand · recharts · Solana wallet-adapter
backend/   FastAPI · SQLite · Redis/in-memory cache · providers (Polymarket, Kalshi, Jupiter, Phoenix, Yahoo, CoinGecko, Trading 212)
engine/    Rust (PyO3 + rayon) Monte Carlo engine
```

## Open-source components
FastAPI, Pydantic, NumPy, rank-bm25, PyO3, rayon, React, Vite, Tailwind CSS, shadcn/ui, Radix, zustand, Recharts,
Solana wallet-adapter, @solana/web3.js, Anthropic and OpenAI SDKs, the MCP Python SDK. Market data: Polymarket, Kalshi,
Jupiter, Phoenix public APIs. All Sidereon code was written during the hackathon.

*Not investment advice. Probabilities come from third-party markets and can be wrong.*
