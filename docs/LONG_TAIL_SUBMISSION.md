# Sidereon: Long Tail submission (Trading & Financial Markets track)

CoinGecko × Superteam **Long Tail** hackathon, build window 1–15 December 2026, submitted on Superteam Earn.
Track: **Trading & Financial Markets**, which asks for tools that help traders "find, size, execute and manage
positions on Solana" and judges with "are the numbers right, and is the risk handled?"

| | |
|---|---|
| **Live app** | https://sidereon.xyz (no sign-up: pick the demo portfolio "Maya", open **Portfolio** → *Can you get out?*) |
| **Code (MIT)** | https://github.com/londrwus/sidereon |
| **Video (≤ 3 min)** | `<VIDEO_URL>` |
| **Team on X** | `<X_HANDLES>` |

## Form answers (copy-paste)

**Project name:** Sidereon

**One-liner:** Event risk and exit risk for everything you hold on Solana: live odds turned into dollar impact, CoinGecko
market data turned into "can you get out, and at what cost", and protection sized to what the market can absorb.

**What it does:** Sidereon reads what you hold (Phantom or Solflare wallets, xStocks, SPL tokens, brokers and
exchanges), finds the prediction markets that price the events able to hurt it, and simulates your portfolio's future
with a Rust Monte Carlo engine. It then sizes a protection you sign in one tap on Solana: a Jupiter outcome token, a
Phoenix perp short or a Jupiter trim. For Long Tail we made CoinGecko its market-data layer for everything on Solana:
every token is priced and risk-modelled from CoinGecko data, every Solana position gets an exit-liquidity read, and
automatic trims are capped by the liquidity CoinGecko reports.

**Role of the CoinGecko API:**
- **Prices:** `/simple/price` for coins. Any other Solana mint (xStocks, long-tail tokens) is priced from its on-chain
  pools via `/onchain/simple/networks/solana/token_price`. Jupiter is only the fallback.
- **History and risk model:** `/coins/{id}/market_chart`, `/coins/solana/contract/{mint}/market_chart` and pool OHLCV.
  A year of history per token feeds its GJR-GARCH volatility and factor betas, so NVDAx or a long-tail token gets its
  own risk model instead of a class average.
- **Exit liquidity:** `/onchain/networks/solana/tokens/{mint}` and its `/pools` by volume. For each position: pool
  liquidity and volume in its exit pools (USDC/USDT/SOL), the cost of selling it all, days to exit at 10% of daily
  volume, the largest sale under 1% impact, and each xStock's premium to its share.
- **Liquidity-aware sizing:** automatic trims never sell more than CoinGecko depth absorbs under 1% impact.

All of this is served in the app, by `GET /api/liquidity`, and by the MCP tool `get_exit_liquidity`.

**How Solana is used:** Wallet connect (Phantom, Solflare). xStocks and SPL tokens are read on chain. Protections are
signed by the user: Jupiter Prediction outcome tokens, Phoenix perps, Jupiter Swap trims. Coverage is read from chain,
risk receipts are stamped with SPL Memo, and protections are shared as Blinks and Solana Pay links. Helius serves RPC.

**Why it matters for traders:** most portfolio tools price a position at its last trade and stop there. On Solana's
long tail, the last trade can be far from what you would actually get. Sidereon shows both the event that could hit a
position and whether you could get out of it, then sizes the protection to the market that exists.

**Numbers we checked** (11 Dec 2026, live):
- **Depth.** NVDAx has $3.4M of liquidity across 9 exit pools and $7.8M of 24h volume. Selling $1.9k costs under 0.1%.
- **Junk pools.** SOL's largest pools by reported reserve are memecoin pairs claiming billions. Without the
  turnover filter, depth reads $15.6B; with it, $14.2M in real SOL/USDC pools.
- **Price sources.** The on-chain price of wrapped SOL ($57.38) sat 0.4% above CoinGecko's aggregated price
  ($57.14) and Jupiter's fill ($57.10). So majors are priced by coin, and impact is measured against a small reference
  sale, not against a price from another source.

## Built during the hackathon

Everything was built from scratch during the Solana *Perps & Prediction Markets* and CoinGecko × Superteam *Long Tail*
hackathons: first commit 5 December 2026, inside the 1–15 December window; full history in the commit log.

## Video checklist (≤ 3 min)

1. 0:00 The problem: a holding's last price is not what you can get, and events move it.
2. 0:20 Demo "Maya": Today, then an event, its dollar impact and a protection signed in Phantom.
3. 1:20 Portfolio → *Can you get out?*: exit cost from a live Jupiter quote, pool liquidity and volume from
   CoinGecko, NVDAx's premium to NVDA, the pools behind it. Keep **"Data by CoinGecko API"** on screen.
4. 2:10 A trim ticket: its cost comes from Jupiter, and on a thin token its size is capped by CoinGecko depth.
5. 2:30 Same data in any AI: `get_exit_liquidity` over MCP.
6. 2:45 Why Solana, and the links.
