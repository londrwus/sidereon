# Partner integrations: test plan and handoff (2026-12-06)

World (world.xyz), Phoenix (phoenix.trade) and Solflare judge the main track. All three are integrated. This file says
what is verified, what still needs testing and what is missing. Deadline: 2026-12-08 4pm ET.

## Ground rules
- Never run `uv sync` / `uv add` in backend/ (breaks the Rust engine). Use `cd backend && uv run --no-sync pytest -q`.
- Frontend: `cd frontend && pnpm exec tsc -b --noEmit`. Run the app with `./dev.sh` (restart it after backend changes).
- Nothing is ever signed server-side. Keys only in the root `.env` (see `.env.example`). Don't commit unless the user asks.
- UI rules: visual-first, few words, plain language ("protection", not "hedge"/VaR), no hover glow, don't touch the landing page.
- Baseline right now: 412 backend tests pass (1 skipped), tsc clean.

## Env vars
| Var | Status | Effect |
|---|---|---|
| `WORLD_API_KEY` | requested, pending | Turns on World markets, World protection orders, Lander send, keyed positions |
| `WORLD_FEE_ACCOUNT`, `WORLD_PLATFORM_FEE_SCALE` | optional, off | Builder fee on World trades (scale must be a number, not empty) |
| `PHOENIX_BUILDER_AUTHORITY`, `PHOENIX_BUILDER_FEE_TRADER` | optional, off | Builder attribution on Phoenix orders |
| `SOLFLARE_NOTIFY_KEY` | not yet requested | Turns on act-tier alerts inside Solflare |
| `SOLFLARE_NOTIFY_URL` | default `https://api.solana.cloud` (returns 404, see below) | Solflare notifications API host |
| `SOLFLARE_NOTIFY_DOMAIN`, `PUBLIC_BASE_URL` | needed for alerts | Domain registered with Solflare; base URL for alert links |
| `HELIUS_API_KEY` | set | Wallet reads (World token detection, stake accounts) |

## World (Solana prediction market; NOT Worldcoin)
Docs: https://docs.world.xyz/llms.txt. Code: `backend/app/providers/markets/world.py`, `backend/app/services/venues/world.py`,
`backend/app/api/world.py` (`GET /api/world/status`, `POST /api/world/send`), `backend/app/providers/portfolio/world_positions.py`,
`frontend/src/lib/world.ts`, tests `backend/tests/test_world.py`.

Verified: tests only (recorded fixtures shaped like the docs). Keyless wallet detection was checked live (`m.world.xyz/<mint>`).

Test without a key:
- [ ] Explore shows a greyed "World · Soon" chip. No World rows, and no World API calls in the backend log.
- [ ] Connect a wallet holding a World outcome token: the holding appears, unpriced, labelled "values show once World is connected".
- [ ] Protecting a World-matched event shows "switches on as soon as ... approved" and a link to world.xyz. `POST /api/world/send` returns 503.

Test with a key (first thing once it arrives):
- [ ] `GET /api/world/status` reports enabled. The market index fills with World markets: odds = orderbook mid, mints present, event grouping right.
- [ ] Volume units look sane against world.xyz (assumed contracts ≈ $1 each, not confirmed in the docs).
- [ ] Catalog paging covers the real catalog (pages through up to ~2,000 events).
- [ ] Protection ticket on a World market: quote, then the unsigned v0 tx signs in **Phantom and Solflare** (partial signing with World's slot empty is unverified), then `/api/world/send` forwards it to Lander and the tx lands. Use a small order ($1 minimum).
- [ ] The send route refuses txs our server didn't build in the last 5 min, and refuses replays.
- [ ] `/api/v1/positions` holdings show in Accounts and reprice from the index.

Known gaps:
- The coverage meter (`coverage.py`, `OnChainCoverage.tsx`) doesn't count World protections.
- Without `REDIS_URL`, the built-order list sits in memory per worker. Multi-worker deploys can reject a send.
- A Polymarket/Kalshi event protected via a matched World market is sized at World's price, which can differ from the quote.

## Phoenix (perps incl. stock/RWA perps)
Docs: https://docs.phoenix.trade/llms.txt (keyless API, perp-api.phoenix.trade). Code: `backend/app/services/venues/phoenix.py`,
`backend/app/providers/portfolio/phoenix_positions.py`, `backend/app/api/phoenix.py` (`/api/phoenix/account`, `/register`,
`/register/submit`, `/deposit`, `/link`), `frontend/src/app/components/PhoenixSetup.tsx`, `PhoenixPositions.tsx`, tests `test_phoenix.py`.

Verified: all read endpoints live. Register, deposit and order (with stop-loss/take-profit) transactions simulate OK on mainnet. `/api/phoenix/account` is correct for a real trader.
Never run live: Phoenix's submit (`send-register-ixs`), a real deposit, a real fill.

Test with a funded wallet (~0.05 SOL + $10 USDC):
- [ ] The protection ticket shows "Open your Phoenix account". One signature, then the account exists (costs ~0.028 SOL rent, which the UI says).
- [ ] "Add $X USDC margin" deposits the right amount. The Protect button enables only after both steps.
- [ ] The order fills. The stop-loss (80% of the way to liquidation) and take-profit (the event's expected move, 3–50%) appear on phoenix.trade.
- [ ] The new position shows in Accounts right away, offsets the matching stock in risk, and counts in the coverage meter.
- [ ] Quote text: funding per day, fees, margin at 2x, and the "market closed / reopens" note on a stock perp outside market hours.
- [ ] A wallet that modifies the register tx gets a 403. Check that Phantom/Solflare don't do this by default (e.g. priority-fee injection).

Known gaps: "close when the event resolves" is approximated by a take-profit (Phoenix closes trigger on price only). No referral code (needs JWT auth). `_assemble` in `hedge.py` is dead code.

## Solflare (wallet)
Docs: https://docs.solflare.com/llms.txt. Code: `backend/app/services/notify_solflare.py`, `backend/app/api/solflare.py`,
`frontend/src/lib/solflare*.ts`, `frontend/src/app/components/SolflareAlerts.tsx`, `useSolflareReturn.ts`,
`ConnectDialog.tsx`, `NoWalletDialog.tsx`, `WalletButton.tsx`, tests `test_solflare.py`.

Verified: headless Chromium against stubs (simulated extension, simulated iPhone deeplink flow, stubbed notifications API).
Not run: the real Solflare extension, the real mobile app, the MetaMask Snap, real alert delivery.

Test:
- [ ] Desktop + real Solflare extension: listed first (gold border); connect; the account shows as "Solflare" with its logo.
- [ ] Desktop without a wallet: "Use Solflare in the browser" opens the web wallet. Try the MetaMask Snap path once.
- [ ] Real phone (iOS Safari + Android Chrome), no wallet: "Open in Solflare" opens the site in Solflare's browser.
      "Stay here, sign in the app": connect, then sign a risk receipt, then return to the verify page.
      Note: the session is mainnet and receipts are devnet; check that Solflare doesn't warn or fail.
- [ ] A wallet with a native stake account and an LST (e.g. JupSOL, bSOL): both count as SOL and show under SOL events.
- [ ] Alerts (needs `SOLFLARE_NOTIFY_KEY` + correct host): subscribe in Solflare, then opt in with one signature, then "Send a test" arrives in the
      wallet. An act-tier autopilot item arrives within ~15 min. Watch/quiet items never arrive. No duplicate within a week, ≤ 4/day.
- [ ] "Also in Solflare Perps" link shows under perp protection on the market page.

Known gaps / blockers:
- **Notifications API host unknown**: the docs don't name it, and the default `api.solana.cloud` returns 404, so the status check shows
  "Solflare did not answer". Get the host + key from Solflare's dashboard.
- Only autopilot act items are sent, not the daily monitor's act tier.
- A hedge signed over the phone deeplink isn't recorded in the hedge list (only a toast).
- Alert opt-in can't sign over the deeplink. Phone users must opt in from Solflare's in-app browser.

## Demo video must show (partners first)
1. Connect with **Solflare**: staked SOL + xStocks + World positions appear as holdings.
2. Events matched to holdings, including **World** markets (odds that settle on Solana).
3. Protect with one signature: a **World** outcome token, or a **Phoenix** perp with in-app onboarding and auto stop/take-profit.
4. Phoenix positions offset stock risk; the coverage meter goes up.
5. An act-tier alert arriving inside **Solflare**.
