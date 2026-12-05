# Sidereon — Architecture & API Contract

> Single source of truth for backend ↔ frontend. If you change a shape, change it here first.

## Pitch (one line)
Sidereon is a personal portfolio manager powered by prediction markets: connect your brokerage and crypto
accounts, see the real odds of every event that could move your money, and hedge it in one tap on Solana.

## Repo layout
```
backend/            Python 3.12, FastAPI, SQLite, Redis (optional, in-memory fallback), uv
  app/
    main.py         FastAPI app factory, routers, CORS, MCP mount
    core/           config (pydantic-settings, reads ../.env), cache (Redis|memory), db (sqlite), http (pooled clients),
                    logging, session
    domain/         pydantic models (the shapes below) — no I/O
    providers/      adapters to the outside world (one class per source, common interface)
      markets/      polymarket.py, kalshi.py, dflow.py (Solana tokenized Kalshi), base.py
      portfolio/    connectors.py (contract + helpers), registry.py (build + catalog), trading212.py, ibkr_flex.py, alpaca.py,
                    tradier.py, etoro.py, solana_wallet.py, evm_wallet.py, bitcoin_wallet.py, exchanges.py (CCXT),
                    polymarket_positions.py, csv_import.py, manual.py, demo.py, base.py
      prices/       yahoo.py, coingecko.py, jupiter.py, markets.py (outcome shares from the index), logos.py, catalog.py
      llm/          anthropic_client.py (Haiku), openai_client.py (embeddings), voyage_client.py (rerank, MongoDB AI key)
    services/       business logic (SOLID: depend on provider interfaces, injected via deps.py)
      market_index.py     ingest + cache + BM25/embedding search over live markets; explore + category counts
      portfolio_history.py  portfolio value over 1D/1W/1M/1Y from historical prices (today's quantities)
      matching.py         holding/thesis -> relevant markets (factor graph + BM25 + embeddings + rerank)
      impact.py           event -> per-holding impact (Delta), factor priors + optional LLM
      risk.py             builds EventRisk list, calls engine
      simulation.py       wrapper around Rust engine (sidereon_engine) with NumPy fallback
      allocation.py       CVaR rebalancer + suggestions
      hedge.py            hedge sizing h = V*|Delta|, quotes, tx building (DFlow/Jupiter when available)
      belief.py           thesis -> markets, market vs user probability, EV, Kelly-capped stake
      attest.py           risk snapshot hash -> Solana memo payload
      brief.py            daily AI brief
    ai/             chat agent (Anthropic tool use, SSE), tool registry shared with MCP
    mcp_server.py   MCP server (streamable HTTP at /mcp) exposing the same tools
    api/            routers: portfolio, accounts, markets, risk, hedge, ask, chat, attest, health
  data/factors.yaml  curated factor graph (factor -> keywords, tickers, sector sign priors)
  tests/
engine/             Rust crate `sidereon_engine` (PyO3 + maturin): Monte Carlo jump-diffusion, CVaR, hedge optimiser
frontend/           Vite + React 19 + TS + Tailwind v4 + shadcn/ui (radix-nova) + zustand + react-router + recharts
  src/landing/      marketing site (route "/")
  src/app/          product (routes "/app/*")
  src/lib/          api client, types.ts (mirror of this doc), format helpers, solana wallet
  src/wasm/sidereon_engine/  generated WebAssembly build of engine/ (engine/build_wasm.sh; do not edit)
docs/
```

## Running (no Docker)
- Backend: `cd backend && uv sync && uv run uvicorn app.main:app --reload --port 8000`
- Engine: `cd engine && uv run --project ../backend maturin develop --release` (optional; NumPy fallback otherwise)
- Frontend: `cd frontend && pnpm dev` (proxies `/api` and `/mcp` to :8000)
- Redis: optional. `REDIS_URL` unset → in-memory TTL cache.

## Sessions
No login for the hackathon demo. Frontend generates a UUID once (localStorage `sidereon.session`) and sends
`X-Sidereon-Session: <uuid>` on every request. All accounts/holdings are scoped to it in SQLite.
A brand-new session can call `POST /api/portfolio/demo` to load the "Maya" demo portfolio.

## Domain shapes (JSON, snake_case)

```ts
type AssetClass = "equity" | "etf" | "crypto" | "stablecoin" | "cash" | "prediction" | "other";
type Provider = "solana" | "trading212" | "ibkr" | "csv" | "coingecko" | "evm" | "manual" | "demo" | "polymarket"
  | "alpaca" | "tradier" | "etoro" | "bitcoin" | "binance" | "coinbase" | "kraken" | "okx" | "bybit";
type CategoryKey = "politics" | "economy" | "crypto" | "tech" | "geopolitics" | "sports" | "culture" | "other";
type Venue = "polymarket" | "kalshi" | "dflow" | "jupiter" | "phoenix";

interface Account { id: string; provider: Provider; label: string; address?: string | null;
  status: "ok" | "error" | "syncing"; error?: string | null; last_synced: string /* ISO */; holdings_count: number; value_usd: number;
  note?: string | null /* last sync: what was hidden, e.g. "4 dust, 120 spam tokens hidden" */; }

interface ConnectorField { name: string; label: string; type: "text" | "password" | "textarea" | "select";
  secret: boolean; help: string; required: boolean; options?: string[]; placeholder?: string; default?: string; }
interface Connector { key: Provider; kind: "broker" | "wallet" | "exchange"; label: string; logo: string | null;
  fields: ConnectorField[]; instructions: string; docs_url: string | null; free: true; }

interface Holding { id: string; account_id: string; symbol: string; name: string; asset_class: AssetClass;
  quantity: number; price_usd: number; value_usd: number; weight: number /* 0..1 of total */;
  change_24h_pct?: number | null;
  logo_url?: string | null /* stocks/ETFs: Parqet PNG (fallback FMP), crypto: CoinGecko image,
                              prediction: market icon, cash: null */;
  source: Provider;
  market_id?: string | null /* prediction only: "polymarket:<id>" (null when the market is not in the index) */; }
// Prediction holdings: symbol = outcome held ("YES" / "NO" / short team name), name = market question,
// quantity = shares, price_usd = outcome probability (a share pays $1), value_usd = current value.

interface Portfolio { accounts: Account[]; holdings: Holding[]; total_value_usd: number;
  change_24h_usd: number; change_24h_pct: number; updated_at: string; }

interface Market { id: string /* "polymarket:<id>" | "kalshi:<ticker>" */; venue: Venue; question: string;
  url: string; image?: string | null /* Polymarket image/icon; Kalshi null -> use category art */;
  category?: CategoryKey | null /* always one of the keys for indexed markets */; tags: string[];
  prob_yes: number /* raw mid, 0..1 */; prob_adj: number /* de-biased */; confidence: number /* 0..1 from spread/depth/volume */;
  volume_usd: number; volume_24h_usd: number; liquidity_usd: number; spread?: number | null;
  end_date?: string | null; start_date?: string | null /* opened for trading */;
  change_24h?: number | null /* YES probability change over 24h in percentage points: +1.5 = 40% -> 41.5% */;
  outcomes: { name: string; price: number }[];
  solana?: { yes_mint?: string; no_mint?: string; tradable: boolean } | null; updated_at: string;
  event_id?: string | null /* venue event: siblings are outcomes of one question */; event_title?: string | null;
  outcome_label?: string | null /* "25 bps decrease", "↑ 150,000" */;
  mutually_exclusive?: boolean /* negRisk: sibling probabilities add up; false = nested ladder */; }

interface PricePoint { t: number /* unix s */; p: number; }
interface PortfolioPoint { t: number /* unix s */; value_usd: number; }
interface MarketCategory { key: CategoryKey; label: string; count: number; }

interface Exposure { symbol: string; holding_id: string; relevance: number /* 0..1 */;
  delta: number /* return if YES minus return if NO, e.g. -0.10 */;
  impact_yes_pct: number /* (1-p)*delta */; impact_no_pct: number /* -p*delta */;
  impact_yes_usd: number; impact_no_usd: number; confidence: number; factor?: string | null; rationale: string;
  logo_url?: string | null /* the holding's logo */; }

interface EventRisk { market: Market; exposures: Exposure[];
  portfolio_impact_yes_usd: number; portfolio_impact_no_usd: number; swing_usd: number /* |yes-no| */;
  severity: "low" | "moderate" | "high"; headline: string /* plain-English one-liner */; }

interface SimulationRequest { horizon_days?: number /* default 90 */; paths?: number /* default 20000 */;
  prob_overrides?: Record<string /* market id */, number>; include_hedges?: boolean; }
interface Simulation { horizon_days: number; paths: number; start_value_usd: number;
  percentiles: Record<"p1"|"p5"|"p10"|"p25"|"p50"|"p75"|"p90"|"p95"|"p99", number> /* USD end values */;
  histogram: { lo: number; hi: number; count: number }[] /* ~40 bins, USD end value */;
  expected_usd: number; var95_usd: number /* positive loss */; cvar95_usd: number;
  prob_loss_10pct: number; prob_gain: number;
  event_contributions: { market_id: string; question: string; cvar_share: number }[];
  engine: "rust" | "numpy"; elapsed_ms: number; }

interface AllocationSuggestion { kind: "trim" | "add" | "hedge" | "diversify"; symbol?: string | null;
  market_id?: string | null; title: string; detail: string; current_weight?: number | null;
  target_weight?: number | null; cvar_improvement_usd?: number | null; }

interface HedgeQuote { instrument: "outcome" | "perp"; market_id: string; question: string; side: "yes" | "no"; venue: Venue;
  shares: number; price: number; cost_usd: number; payout_usd: number;
  protected_loss_usd: number; coverage: number /* 0..1 */;
  unhedged: { yes_usd: number; no_usd: number }; hedged: { yes_usd: number; no_usd: number };
  executable_on_solana: boolean; perp_symbol?: string | null; perp_notional_usd?: number | null; note: string; }

interface BeliefRequest { text: string; conviction?: number /* 0..1 optional */; }
interface BeliefResult { interpretation: string /* restated claim */; direction: "yes" | "no";
  markets: { market: Market; relevance: number; stance: "agrees" | "opposes"; }[];
  market_prob: number; user_prob: number; gap_pts: number;
  holdings_affected: { symbol: string; impact_usd: number }[]; portfolio_impact_usd: number;
  ev_per_dollar: number; kelly_stake_usd: number; narrative: string; }

interface Attestation { snapshot_hash: string /* sha256 hex */; memo: string /* <= 200 chars */;
  summary: Record<string, unknown>; created_at: string; cluster: "devnet" | "mainnet-beta"; }
```

## Endpoints (all JSON, prefix /api)
| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | /health | – | `{status, engine, cache, llm: bool, markets_indexed}` |
| GET | /portfolio | – | `Portfolio` |
| GET | /portfolio/history | `range=1D\|1W\|1M\|1Y` (default 1M) | `PortfolioPoint[]` (regular grid: 5 min / 1 h / 4 h / 1 day; last point = current total) |
| POST | /portfolio/demo | – | `Portfolio` (loads Maya's demo, incl. a small Polymarket account picked from live markets) |
| GET | /accounts/providers | – | `Connector[]` (connectors gallery, see "Connectors") |
| POST | /accounts/connect | `{provider, label?, credentials?: {<field name>: string}}`; legacy `{provider, label?, address?, api_key?, api_secret?}` still accepted | `Account` (credentials are encrypted at rest and never returned; `provider:"polymarket"` + `address` = wallet/proxy 0x address → prediction holdings) |
| POST | /accounts/import-csv | multipart `file`, `label?` | `Account` (columns auto-detected: symbol, quantity, optional price) |
| POST | /accounts/manual | `{label?, holdings:[{symbol, quantity}]}` | `Account` |
| DELETE | /accounts/{id} | – | `{ok:true}` |
| POST | /accounts/{id}/sync | – | `Account` (re-fetches from the source with the stored credentials) |
| GET | /markets/search | `q, limit=20` | `Market[]` |
| GET | /markets/trending | `limit=20, category?` | `Market[]` |
| GET | /markets/explore | `category?, sort=trending\|movers\|ending\|new, limit=24 (≤100), offset=0` | `Market[]`; header `X-Total-Count` = rows for that filter |
| GET | /markets/categories | – | `MarketCategory[]` (all 8 keys in display order; count = /explore rows for that key) |
| GET | /markets/{id} | – | `Market` |
| GET | /markets/{id}/history | `interval=1w` | `PricePoint[]` |
| GET | /risk/events | `limit=12` | `EventRisk[]` (sorted by swing) |
| GET | /holdings/{symbol}/events | – | `EventRisk[]` for one holding |
| POST | /risk/simulate | `SimulationRequest` | `Simulation` |
| GET | /risk/model | `horizon_days=90` (1..1825) | `RiskModel`: simulation inputs for the in-browser WASM engine (see "Instant what-ifs") |
| GET | /overview | `events=8` (1..30), `horizon_days=90`, `range=1M` | `{portfolio, events: EventRisk[], simulation: Simulation\|null, history: PortfolioPoint[], elapsed_ms}`: first paint in one round trip, never waits for the LLM |
| GET | /risk/allocation | – | `AllocationSuggestion[]` |
| POST | /hedge/quote | `{instrument="outcome"|"perp", market_id, coverage=0.5, budget_usd?}` | `HedgeQuote` |
| POST | /hedge/transaction | `{instrument, market_id, side, shares, wallet}` | `{transaction_b64?: string, venue, note}` (unsigned; null when not executable) |
| POST | /ask/belief | `BeliefRequest` | `BeliefResult` |
| POST | /chat | `{messages:[{role, content}]}` | SSE stream: `data: {"type":"text","delta":"..."}` / `{"type":"tool","name","input","result_preview"}` / `{"type":"done"}` |
| POST | /attest | `{wallet?}` | `Attestation` |
| GET | /brief | – | `{headline, bullets: string[], generated_by: "llm"|"rules"}` |

MCP (streamable HTTP) at `/mcp` exposes tools: `get_portfolio`, `get_event_risks`, `search_markets`,
`simulate_portfolio`, `quote_hedge`, `analyze_belief`, `get_allocation_suggestions`.
Chat uses the same tool registry (`app/ai/tools.py`).

## Trader data (logos, explore, history, prediction positions)
- Logos (`providers/prices/logos.py`): stocks/ETFs try Parqet with the Yahoo symbol (`VWRL.L`), then the base symbol,
  then FMP `image-stock`; each URL is verified once (browser UA; Parqet 403s bare clients) and cached 7 days (misses 1
  day). Crypto: static CoinGecko map for common coins, else CoinGecko search. Filled on store and on read (persisted).
- Explore pool = live markets (`market_quality.is_live`: not expired, not dead, not decided) minus Kalshi twins of
  listed Polymarket markets. trending = 24h volume; movers = |change_24h| (24h volume ≥ $1k, resolving > 24h away);
  ending = soonest end_date; new = latest start_date. All but `ending` keep ≤ 2 outcomes per event. No category
  filter = every category including sports (unlike /markets/trending). Legacy keys (`economics`, `world`) are accepted.
- Portfolio history: today's quantities × historical prices; each holding's path is scaled so it ends at today's value
  (FX and pence quotes cancel). Yahoo chart (stocks/ETFs/FX), CoinGecko market_chart (crypto; Yahoo `<SYM>-USD` when
  throttled), market price history for prediction shares (NO = 1 - p), cash/stablecoins flat. Series are cached with
  stale-while-revalidate; the demo's series are warmed at startup and every 5 min.
- Polymarket import: Data API `GET https://data-api.polymarket.com/v2/positions?user=<address>` (v1 `/positions` is
  retired; the mapper reads both shapes), condition ids → market ids via Gamma `/markets?condition_ids=`. Prediction
  shares reprice from the market index between syncs and are excluded from the factor/risk model (they are event
  bets, not assets an event moves) and from the risk cache key.

## Connectors (free portfolio sync: `providers/portfolio/*`, catalog at GET /api/accounts/providers)
Every connector is free with no usage caps of ours: official free APIs or open-source libraries, each user brings their
own read-only credentials (no SnapTrade/Plaid/paid aggregators). One class per source implements the `Connector`
contract (`connectors.py`): `spec` (catalog entry: key, kind, label, logo, form fields, instructions), `prepare(values,
label)` (validates the form into a public address and/or a credentials dict) and `fetch(SourceAccount)` (returns
`PositionDraft`s, optionally a `SyncResult` with a `note` of what was hidden). `registry.py` builds all of them from one
`ConnectorContext` (shared HTTP client, Yahoo/CoinGecko/Jupiter price providers, PriceBook) and serves the catalog;
the PortfolioService prices, resolves logos and stores the drafts as `Holding`s.

| key | kind | source | credentials (form fields) |
|---|---|---|---|
| trading212 | broker | Trading 212 Public API: positions (incl. pie shares), account summary cash (incl. pie cash); live/demo auto-detect; ticker → Yahoo symbol, ISIN search fallback; 429 backoff on `x-ratelimit-reset` | api_key, api_secret, env |
| ibkr | broker | IBKR Flex Web Service: SendRequest → GetStatement polling (1019 = in progress); OpenPositions (SUMMARY over LOT) + CashReport; options/futures summarised per underlying; FX → USD | token, query_id |
| alpaca | broker | Alpaca Trading API `/v2/positions` + `/v2/account` (live or paper) | api_key_id, api_secret_key, env |
| tradier | broker | Tradier Brokerage API: profile → accounts → positions + balances (+ quotes) | access_token, env |
| etoro | broker | eToro Public API `/trading/info/portfolio` (+ copy-trading mirrors), instrument metadata + rates; shorts/leveraged CFDs skipped (counted) | public_api_key, user_key, env |
| solana | wallet | Solana JSON-RPC (SOLANA_RPC_URL or Helius if HELIUS_API_KEY): getMultipleAccounts (SOL, all addresses in one call), getTokenAccountsByOwner (SPL + Token-2022), getProgramAccounts on the Stake program (staker/withdrawer memcmp) → "SOL-STAKED"; LSTs/tokens priced by Jupiter Price v3, names/logos/verification by Jupiter Tokens v2 (cached) | addresses (any number) |
| evm | wallet | Blockscout public API v2 per chain (Ethereum `eth.blockscout.com`, Optimism `explorer.optimism.io`, Base/Arbitrum/Polygon `*.blockscout.com`): native balance + ERC-20 tokens (scam flags, exchange rates). Each chain+address gets 20 s; when an instance is down or Cloudflare-blocked (base/arbitrum/polygon 403 from some IPs) the chain falls back to a free public RPC node (native balance + `balanceOf` for a vetted list of major tokens). Known symbols priced via the PriceBook (CoinGecko); others at Blockscout's rate (`usd:<price>`, refreshed per sync). Same symbol across chains merges. `api.blockscout.com` (multichain) needs a paid key: not used | addresses (any number) |
| bitcoin | wallet | mempool.space `/api/address/{addr}` (chain + mempool stats; blockstream.info fallback, same Esplora API). Addresses 1…/3…/bc1q…/bc1p… (checksums verified) and xpub/ypub/zpub (BIP32 public derivation, receive+change, gap limit 20, 90 s budget); private keys (xprv) are refused | addresses / xpubs (any number) |
| polymarket | wallet | Polymarket Data API positions → prediction holdings | address |
| binance, coinbase, kraken, okx, bybit | exchange | CCXT (open source, `ccxt.async_support`) `fetch_balance` with read-only keys (+ funding wallet on Binance/OKX/Bybit, best effort); asset codes normalised (XXBT→BTC, `.S/.F/.M` staking suffixes, Binance `LD` earn); priced via the PriceBook, exchange ticker as fallback; errors mapped by exception type only | api_key, secret (+ password for OKX; Coinbase CDP key name + PEM private key) |

- Hidden positions: dust (< $1), unpriced or unverified/spam/scam-flagged tokens, illiquid tokens (Solana: worth more
  than the token's whole pool liquidity; EVM: < $1k daily volume or worth more than it), NFTs, shorts/leveraged CFDs.
  Counts are returned as `Account.note`.
- Security: credentials are validated (length, charset, options), encrypted at rest with Fernet (`core/secrets.py`;
  key = `SIDEREON_SECRET_KEY` or a generated, gitignored `backend/.sidereon_secret.key`), never returned by the API and
  never logged (httpx request URLs are redacted of `t=`, `token=`, `api-key=`, ...; connector errors carry no
  upstream text that could echo a key). Old obfuscated rows (`v1:`) are re-encrypted on startup.
- Rate limits: shared `request_with_retry` (exponential backoff + jitter on 429/5xx, honours `Retry-After` and
  `x-ratelimit-reset`) and small concurrency limits (`gather_limited`), so public endpoints are not hammered.
- Adding a connector: one class + one line in `registry._FACTORIES`; the frontend renders the gallery from the catalog.

## Key formulas (see docs/research/03-methodology.md)
- impact_yes = (1-p)·Δ, impact_no = -p·Δ (price already embeds p).
- Hedge shares h = V·|Δ| on the side that pays in the bad state; coverage scales h (default 0.5). One sizing function
  (`hedge.size_outcome_hedge`) serves /hedge/quote and the hedged /risk/simulate, so both describe the same position.
- Liveness (`services/market_quality.py`): expired, dead (no trades today and a thin/no book) and decided (≤1%/≥99%)
  markets never reach matching or the event list; search drops expired/dead/<0.3% and ranks ≤1% lower, and shows a
  Polymarket market instead of its Kalshi twin. Event ranking = |D|·√(p(1-p)) × confidence × relevance × market
  quality (liquidity + venue confidence). Every holding an event moves gets an exposure, not only the ones whose
  retrieval found it. Odds in server-written text use `odds_label` (whole %, half up, same as the UI).
- Belief stake = quarter-Kelly (p_user' - c')/(1-c'), p_user' shrunk toward market, cap 2% of portfolio.
- Simulation: correlated GBM diffusion (Ledoit-Wolf-ish covariance from asset-class priors / history) + event jumps
  with Bernoulli(p_adj) resolution; outputs VaR/CVaR at 95%.

## Design language (from sidereon.pen)
- Fonts: Halant (display serif), Inter (UI), Geist Mono (labels, uppercase, letter-spacing ~0.12em).
- Colors: ink #111111 / #151515 / #171717 / #1A1A1A, lines #242424/#2E2E2E; paper #F2F1EE / #E8E6E1, line #D9D6CF;
  text dark #121212, muted #6B6862, light #F4F2EE, dim #8C8880; gold #C69A5B, gold-light #E3C79A, bronze #7A5230;
  up #8FBF8A, down #D9775C. Metallic gold gradient: 135deg #4A3018 → #8A5E34 35% → #D9BC8C 62% → #A87B4F 80% → #5E3F1F.
- Gold button gradient: #8A5E34 → #C69A5B 45% → #E8D2A8 70% → #B3854D.
- Big serif numbers with dimmed decimals ($128,486<span dim>.07</span>). Pill buttons, mono uppercase eyebrows.
- Imagery in frontend/public/assets: coast.webp (hero + final CTA), astronomer.webp, astrolabe/coins/telescope/compass.webp
  (gold objects on light grey — use mix-blend-mode: multiply on paper backgrounds).
- Logo mark: 7x7 pixel sparkle (rows widths 1,1,3,7,3,1,1 centred) + "Sidereon" in Halant 600.

## Solana execution (from docs/research/02-data-and-integrations.md, verified 2026-12-04)
- Outcome hedges: Jupiter Prediction API (Polymarket-backed markets buildable keyless; Kalshi-backed buys disabled; min $5; 0.5 rps keyless; mainnet).
- Perp hedges for equities/indices/crypto: Phoenix perps (115 markets incl. 52 US equities, SPY, QQQ, TLT, gold). Keyless market data.
  `instrument="perp"`: market_id = "phoenix:<SYMBOL>", hedge = short notional ≈ coverage·V·|Δ-implied beta|.
- Attestation: SPL Memo tx on devnet signed by the user's wallet in the browser.
- Wallet: @solana/wallet-adapter-react (Wallet Standard). PIN @solana/web3.js@1 (3.x breaks the adapter).
- Drift/Drift BET are dead (2026). DFlow needs a key. Kalshi blocks browser Origin -> backend only.

## Latency: first paint, pooled HTTP, instant what-ifs
- **Pooled HTTP** (`app/core/http.py`): every outbound call uses `get_client(name)`, one long-lived `httpx.AsyncClient`
  per provider/host (HTTP/1.1, keep-alive 90 s, 64 connections, connect timeout 5 s, per-request timeouts), all sharing
  one SSL context (the CA-bundle load costs ~0.5 s on Windows, now paid once at startup off the event loop). The
  Anthropic and OpenAI SDK clients get theirs via `sdk_http_client()`; all are closed in the FastAPI lifespan. The
  lifespan pre-builds the SDK clients and services and touches the Anthropic / OpenAI / Voyage hosts every 60 s so a
  new search or belief reuses an open TLS connection. New providers: `from app.core.http import get_client`.
- **Precompute on change** (`services/precompute.py`, `PrecomputeMiddleware` in main.py): after any successful
  POST/DELETE under `/api/accounts` or `POST /api/portfolio/demo`, the session's analysis (rules first; LLM views
  fetched in the background, rebuilt when they land), event list, simulations for 30/90/365 days, the 90-day risk
  model and the 1M (then 1W/1D/1Y) history are computed in the background, so the next screens read from cache. A
  background analysis rebuild re-runs the simulations (the simulation cache key includes the analysis build time).
- **GET /overview**: portfolio, top events, simulation and history in one round trip. A cold analysis is built
  rules-first (`fast=True`: never waits for the LLM or the demo warm-up); an uncached history waits at most 1 s from the request start, then
  returns `history: []` and keeps loading. A cold overview also schedules the precompute.
- **Search**: query vectors live in an in-process LRU (2048) in front of the cache (7 days), the 256 most recent are
  persisted in the `meta` table (`search:qvecs`) and common queries are embedded in one batch at startup. A new
  search waits at most 300 ms for its embedding; if it is late the answer is BM25 + popularity (no rerank, not cached)
  and the full search (vector + rerank) finishes in the background, so repeating the query is a cache hit. A rerank
  slower than 1.5 s also finishes in the background and fills the rerank cache.

### Instant what-ifs (WebAssembly engine)
`GET /api/risk/model?horizon_days=90` (cached per analysis build, 300 s) returns the simulation inputs of the session's
portfolio: `RiskModel = {version, portfolio_key, start_value_usd, horizon_days, horizons: [30, 90, 365], paths: 20000,
seed: 7, student_t_df: 5, event_corr: 0.25, shrink: 0.1, assets: [{holding_id, symbol, name, value_usd}],
values[N], mu[N] (annual premium), vol[N], corr[N][N], events: [{market_id, question, prob_market, prob,
years_to_resolution, flip, deltas[N]}], inputs: {values, mu, cov, event_probs, event_deltas, event_corr, horizon_days,
paths, seed, student_t_df, market_ids, questions}}` (N = holdings in the risk model, prediction shares excluded; events
= the top 12 non-price-level events, the same as POST /risk/simulate). `inputs` are exactly the engine arguments the
server uses for that horizon without overrides or hedges. The browser runs them with the WASM build of
`sidereon_engine` (engine/README.md, "WebAssembly"):

```ts
import init, { simulate, simulateModel } from "@/wasm/sidereon_engine/sidereon_engine.js"; // src/wasm/...
await init();                                   // fetches sidereon_engine_bg.wasm (Vite resolves the URL)
const model = await api.get<RiskModel>("/risk/model");
simulate(model.inputs);                          // == POST /risk/simulate {horizon_days: 90}
simulateModel(model, { horizon_days: 365, prob_overrides: { [marketId]: 0.8 } });  // what-if, ~9 ms at 20k paths
```

`simulateModel` re-derives the inputs like `RiskServiceImpl.sim_inputs`: per event `d = deltas·sqrt(min(1, T /
years_to_resolution))`, belief drift `mu += (q - prob_market)·d / T`, event variance `q(1-q)d²` taken out of the
diffusion variance (floored at half), orientation (`flip`: q, d -> 1-q, -d), covariance `corr ∘ vol'vol'ᵀ` shrunk
off-diagonal by `shrink`. Same seed => same numbers as the server (parity tests: engine/tests/test_wasm_parity.py,
backend/tests/test_overview_model.py). Overrides on markets outside `events` and hedged runs still need POST
/risk/simulate.
