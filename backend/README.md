## Data layer

Live market + portfolio data behind the API: Polymarket and Kalshi markets, Yahoo / CoinGecko / Jupiter prices,
Solana wallets, Trading 212, CSV/manual imports and the "Maya" demo portfolio. Keyless except for an optional
`HELIUS_API_KEY` (faster Solana RPC). Everything degrades gracefully: failed venues keep their previous markets,
a snapshot in SQLite serves markets offline, and the demo has static fallback prices.

```bash
cd backend
uv sync
uv run uvicorn app.main:app --port 8000          # first market ingest ~5 s, then every 5 min
uv run python -m pytest tests/test_data_*.py      # offline tests (HTTP mocked)
SIDEREON_LIVE_TESTS=1 uv run python -m pytest tests/test_data_portfolio.py -k live   # live smoke test
```

All requests send `X-Sidereon-Session: <uuid>`; accounts and holdings are scoped to it.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/health` | `{status, engine, cache, llm, markets_indexed}` |
| GET | `/api/portfolio` | holdings repriced live (60 s cache), weights, 24h change |
| POST | `/api/portfolio/demo` | (re)loads Maya's ~$128k demo, replacing earlier demo accounts |
| POST | `/api/accounts/connect` | `{provider:"solana", address}` or `{provider:"trading212", api_key, api_secret}` |
| POST | `/api/accounts/import-csv` | multipart `file` (+`label`); generic, Trading 212, IBKR, Coinbase, CMC formats |
| POST | `/api/accounts/manual` | `{label?, holdings:[{symbol, quantity}]}` |
| DELETE | `/api/accounts/{id}` | |
| POST | `/api/accounts/{id}/sync` | re-fetches live accounts; failures come back as `status:"error"` + `error` |
| GET | `/api/markets/search?q=&limit=` | BM25 (+ embeddings / rerank when the AI layer is configured) |
| GET | `/api/markets/trending?limit=&category=` | by 24h volume, max 2 per event; sports only when asked |
| GET | `/api/markets/{id}` | id `polymarket:<id>` or `kalshi:<ticker>`; live mid refresh (15 s) |
| GET | `/api/markets/{id}/history?interval=1w` | `1h,6h,1d,1w,1m,max` → `[{t, p}]` |

Layout: `app/providers/markets` (Polymarket, Kalshi, shared methodology in `base.py`: `prob_adj` = mild
horizon-aware log-odds recalibration, `confidence` = Beta concentration from prior-week volume, spread, horizon),
`app/providers/prices` (Yahoo, CoinGecko, Jupiter, `catalog.py` symbol map + `PriceBook` router with fallbacks),
`app/providers/portfolio` (sources), `app/services/market_index.py`, `app/services/portfolio.py`, `app/core/db.py`.

Notes:
- Trading 212 keys are stored only server-side in SQLite, **obfuscated** (keystream XOR + MAC) with a random key in
  the DB's `meta` table (or from `SIDEREON_SECRET_KEY`). This hides them from casual reads of rows; it is not
  encryption against someone who has the DB file (which is gitignored).
- Kalshi is ingested from curated macro/crypto series plus the first pages of open events; sports and
  intraday (< 2 h) Kalshi markets are skipped. Kalshi volumes are contract counts ($1 notional each).
- `solana.tradable` is set for Polymarket markets listed by Jupiter Prediction (top ~300 events, refreshed 30 min).
