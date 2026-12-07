<div align="center">

# Sidereon

### Know what's coming for your portfolio.

**Prediction markets as a risk-data layer for every portfolio, on Solana.**

[Live demo](https://sidereon.xyz) · [3-min video](<VIDEO_URL>) · [Hackathon write-up](docs/SUBMISSION.md) · [MCP server](docs/MCP.md) · [Architecture](docs/ARCHITECTURE.md)

![Rust](https://img.shields.io/badge/engine-Rust%20%2B%20WASM-black) ![Solana](https://img.shields.io/badge/Solana-mainnet-9945FF) ![Tests](https://img.shields.io/badge/tests-677%20passing-2ea44f) ![MCP](https://img.shields.io/badge/MCP-19%20tools-blue) ![License](https://img.shields.io/badge/license-MIT-lightgrey)

<img src="docs/design/platform-live-v4/today-1920.png" alt="Sidereon Today screen: the events that move your portfolio, with dollar impact" width="900">

</div>

---

Your portfolio is exposed to events: an export ban, a Fed decision, an exchange hack. Prediction markets already put
real-money odds on those events. **Sidereon is a protect button for event risk.** It matches every holding to the live
markets that move it, shows what each outcome does to *your* money, simulates 20,000 futures in milliseconds, and sizes
a protection that pays you when the news hurts, **signed in your own wallet on Solana**.

> "9% chance China moves on Taiwan by 2027. That would cost you **$13,752**. **$1,175** of YES pays **$13,050** if it happens. **[Sign in Phantom]**"
> <sub>demo portfolio "Maya", live odds, 7 Dec 2026</sub>

**Signed on Solana mainnet:** [Jupiter Prediction protection](<SOLSCAN_JUP>) · [Phoenix NVDA short](<SOLSCAN_PHOENIX>) · [NVDAx trim](<SOLSCAN_TRIM>) · [risk receipt](<SOLSCAN_RECEIPT>)

## The loop

| | | |
|---|---|---|
| **1 · Connect** | Phantom or Solflare (NVDAx counts as Nvidia), Solana, EVM and Bitcoin addresses, 5 brokers, 5 exchanges, prediction and perp positions, CSV | 16 read-only connectors |
| **2 · Foresee** | Every holding matched to live Polymarket and Kalshi markets (World with its API key): *if YES, if NO, the swing* in dollars | up to 5,000 markets, refreshed every 5 min |
| **3 · Simulate** | Forecast cone, bad case, the events driving it; drag any event's odds and watch it redraw | 20k futures in ~4 ms (Rust), 8.6 ms in your browser (WASM) |
| **4 · Protect** | Outcome token (Jupiter Prediction), perp short (Phoenix) or trim (Jupiter Swap), sized automatically | one signature each, non-custodial |
| **5 · Prove** | On-chain coverage meter, risk receipts on Solana, Blinks and Solana Pay to share a protection | public verify page |

<p align="center">
  <img src="docs/design/platform-live-v4/future-1920.png" alt="Future: forecast cone and live what-if" width="440">
  <img src="docs/design/platform-live-v4/protect-1920.png" alt="Protect: coverage meter and one-signature protections" width="440">
</p>

## Why Solana

**The whole loop lives on Solana: your stocks (xStocks), the odds (Jupiter Prediction, World), the protection
(Phoenix, Jupiter), the proof (SPL Memo receipts) and the sharing (Blinks, Solana Pay).** NVDAx, the outcome token
that protects it and the Phoenix NVDA perp sit in one wallet under one signature, and a $5–$50 protection is worth
buying when the fee is a fraction of a cent. Remove Solana and only a read-only dashboard is left.

## Built with our partners

| | Status | |
|---|---|---|
| **Phoenix** | live, keyless | Equity, index, gold, Treasury and crypto perp protections with stop-loss and take-profit, in-app onboarding, open perps as holdings, Flight builder code support |
| **Phantom** | live | Phantom-first connect, protections sent by Phantom itself (its simulation and safety checks stay in the loop), mobile deeplinks (encrypted connect, sign, sign message), "Open in Phantom" links and QR; World positions from [Phantom's Predict tab](https://help.phantom.com/hc/en-us/articles/47187740851731-Trade-predictions-in-Phantom) detected in the wallet |
| **Solflare** | live | Wallet adapter and mobile deeplinks, stake accounts read as SOL, risk alerts as Solflare notifications |
| **Jupiter** | live, keyless | Prediction (markets, orders, positions), Swap (trims, staking), Price and Tokens |
| **World** | built, on with API key | Official Metadata, Order and Lander APIs: Solana-native markets next to Polymarket and Kalshi, in-wallet orders relayed to Lander, positions as holdings |
| **Helius** | live | Mainnet RPC for wallet reads and the transaction relay |

## Under the hood

```mermaid
flowchart LR
  W[Wallets · brokers · exchanges · CSV] --> P[Portfolio]
  M[Polymarket · Kalshi · World] --> X[Market index]
  P --> MA[Matching<br/>factor graph + BM25 + embeddings + rerank]
  X --> MA
  MA --> I[Impact model]
  I --> E[Rust engine<br/>PyO3 + rayon / WASM]
  E --> UI[Web app]
  E --> API[REST · MCP · Blinks]
  UI --> S[Solana: Jupiter · World · Phoenix · Memo receipts]
```

**Engine** (`engine/`, Rust): correlated, fat-tailed (multivariate Student-t) diffusion plus prediction-market events
as copula-linked jumps. Deterministic Xoshiro streams give the same result on any thread count, and native and
WebAssembly agree to 3e-11 USD.

| Futures | Rust, all cores | Vectorised NumPy reference |
|---:|---:|---:|
| 20,000 | **3.8 ms** | 106.6 ms |
| 100,000 | **14.0 ms** | 248.9 ms |
| 1,000,000 | **94.2 ms** | 1,180.9 ms |
| 20,000 in the browser (WASM, 1 thread) | **8.6 ms** | no server round trip |

<sub>10 assets, 8 events, 90 days, 12-thread laptop. Reproduce: `cd backend && uv run --no-sync python ../engine/benches/bench.py`</sub>

**Models, backtested** (`backend/data/model_pack.json`, `docs/research/quant/06-fit-report.md`): GJR-GARCH volatility,
ridge factor betas and fat tails, fitted on 27 years of market data and 73,635 resolved Polymarket price rows. The
weekly 95% VaR breaches **4.76%** of the time over 8,510 portfolio-weeks with no look-ahead (Kupiec p = 0.30, a pass), and the 4-week VaR
passes on 16 of 16 portfolios. Recalibrating market odds did not beat the raw odds out of sample, so Sidereon uses
them as they are; signals that lost money out of sample are switched off.

**Decisions, not dashboards:** a closed-form hedge size under CRRA utility and a greedy plan of small steps scored on
common random numbers. One risk-aversion number, set by portfolio size, drives them all, so there are no knobs.

**AI-native:** an in-app analyst (Claude with tool use) and an MCP server with 19 tools and 4 prompts:

```bash
claude mcp add --transport http sidereon https://sidereon.xyz/mcp
```

## Run it locally

Requirements: Python 3.12 + [uv](https://docs.astral.sh/uv/), Node 20+ + pnpm, Rust (optional, for the fast engine).

```bash
cp .env.example .env          # every key is optional; features without a key say so
./dev.sh                      # backend :8000 + frontend :5173
# or separately
cd backend && uv sync && uv run uvicorn app.main:app --port 8000
cd frontend && pnpm install && pnpm dev
# Rust engine (otherwise a NumPy fallback); re-run after any `uv sync`
cd backend && uv run maturin develop --release -m ../engine/Cargo.toml
# browser engine
cd engine && ./build_wasm.sh
```

Tests: `cd backend && uv run --no-sync pytest` (620) · `cd backend && uv run --no-sync pytest ../engine/tests` (35: native vs NumPy and vs WASM) · `cd engine && cargo test` (22).

## Deploy (Ubuntu 24.04)

```bash
git clone https://github.com/londrwus/sidereon.git /opt/sidereon
sudo bash /opt/sidereon/deploy.sh             # later: sudo bash /opt/sidereon/deploy.sh update
```

One idempotent script: nginx + Let's Encrypt, systemd service with a health watchdog, daily backups, firewall. See
[docs/DEPLOY.md](docs/DEPLOY.md).

## Repository

```
engine/     Rust Monte Carlo engine (PyO3 + rayon, wasm-bindgen)
backend/    FastAPI: connectors, market index, matching, quant, Solana venues, Blinks, receipts, AI, MCP
frontend/   React 19 + TypeScript + Vite + Tailwind v4 + Solana wallet-adapter
docs/       product, architecture, MCP, research and fit reports
```

## Security and honesty

- **Non-custodial:** the server only builds unsigned transactions, and you sign everything in your wallet. Broker keys
  are read-only and encrypted at rest.
- **Never trades on its own:** Autopilot prepares alerts and tickets only.
- Built entirely during the Solana *Perps & Prediction Markets* hackathon (Dec 2026). Open-source libraries and data
  sources are listed in [docs/SUBMISSION.md](docs/SUBMISSION.md#11-open-source-components-and-data).

*Not investment advice. Probabilities come from third-party markets and can be wrong.*

MIT licensed.
