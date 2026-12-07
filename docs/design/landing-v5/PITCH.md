# Sidereon landing v5: pitch

Design round only. Every number below was checked against code (sources at the end).

## Positioning

**Sidereon: the risk-intelligence platform for everything you own.**
Plain words (a 61-year-old gets it in 5 seconds): **"See what could happen to your money, and protect it."**

Hero copy options. The layout and visual stay the same; only the words change. The current "for your book" is trader jargon, so drop it.

| # | Headline | Subline (<= 10 words) |
|---|---|---|
| A (pick) | Know what's coming for your money. | Risk intelligence for everything you own, priced by live odds. |
| B | See your money's future. Protect it. | Every account, one risk view, live from prediction markets. |
| C | Your portfolio, one step ahead. | Live odds show what's coming. We help you prepare. |

Eyebrow above the headline: `RISK-INTELLIGENCE PLATFORM`. This is where the category goes, not in the headline.

## Journey (order kept: each step needs the one before it)

Hero -> Works with (keep) -> 1 Connect -> 2 Future -> 3 What if you're right? -> 4 Insurance -> 5 Autopilot -> 6 Any AI (MCP) -> For Teams, Final CTA, Footer (keep).
Why: you see your accounts, then their future, then your own view of it. Next comes protecting against the bad case, then letting it run on its own, then using it from any AI. Autopilot comes after Insurance because its main job is preparing that protection.

## Sections

### 1. Connect every account
- **Idea:** all your money in one picture.
- **Headline:** Every account. One picture.
- **Subline:** Brokers, wallets and exchanges. Read-only, set up in a minute.
- **Proof visual:** logo stack flowing into one net-worth number and an allocation ring. Pen s1 B `pYDf1` (or A `c3NRX4`); app Accounts plus ConnectDialog.
- **Number:** **16 connectors** (plus CSV and manual entry). Note: Pen s1 B says "14"; the backend registry has 16. Fix it.
- **Avoid:** API key, aggregation, sync, integration, OAuth.

### 2. Your portfolio's future
- **Idea:** a weather forecast for your money.
- **Headline:** The future of your money.
- **Subline:** Live odds become a range for what you own.
- **Proof visual:** Forecast Cone `t9wbSn` with event pins (painting thumbnails and odds) on the cone. Pen s2 A `DHL2X` (or C `cOeFI`, painting cards for upcoming events).
- **Number:** **Bad case: -$20,564** (demo portfolio, 1 in 20, 90 days), shown next to the likely value.
- **Avoid:** VaR, CVaR, Monte Carlo, distribution, percentile, exposure.

### 3. What if you're right?
- **Idea:** type a hunch, see your money move.
- **Headline:** What if you're right?
- **Subline:** Say what you believe. Watch your portfolio redraw.
- **Proof visual:** Belief Composer `GCV4o` ("I think...", chips), then a second cone in terracotta next to the crowd's, then per-holding dollar bars. Pen s3 A `MRqdV` (or B `e3EraC`, "Two futures. Pick yours.").
- **Number:** **+$3,840 if you're right** (demo: "Fed cuts in January", per-holding bars).
- **Avoid:** bet, edge, Kelly, EV, alpha, "beat the market".

### 4. Insurance for your portfolio
- **Idea:** pay a little now, get paid if it hurts.
- **Headline:** Insurance for your portfolio.
- **Subline:** Pay a little now. Get paid if it happens.
- **Proof visual:** three-part flow (coins = you pay, painting = the event with odds, compass medal = you get back), then Protection Bars `sFYXX` (unprotected vs protected) and Coverage Gauge `Ej757`. Pen s4 A `U8h0aJ` (or B `w6PmM3`, "Make your worst case smaller").
- **Number:** **Pay $460 -> get $2,000 if it happens.**
- **True extra worth one line:** "We tell you when it isn't worth it." (The sizing returns 0 when cover costs more than it saves.)
- **Avoid:** hedge, outcome token, perp, delta, notional. Also "always profitable", "risk-free" and "guaranteed".

### 5. Autopilot
- **Idea:** it watches and prepares; you just approve.
- **Headline:** Your portfolio, on autopilot.
- **Subline:** It watches the odds and prepares better moves. You sign.
- **Proof visual:** a live engine counter ("20,000 futures ... 8.6 ms"), Rule Rows `Rd7di` ("If AI-bubble odds > 25% -> prepare cover"), a notification card "PAY $460 -> GET $2,000 · Review", and Best-mix weight bars (before/after). App v3 Autopilot `Z2Bzt`; Pen s4 C `vVeyK` is the starting point. **Needs 3 new Pen designs.**
- **Number:** **20,000 futures in under 10 ms** (in your browser).
- **Second line, small (Best mix):** "More expected gain. Same bad case."
- **Avoid:** "trades for you", "AI trading bot", "set and forget", "beats the market", quant, LP, CVaR, optimiser.

### 6. Any AI (MCP)
- **Idea:** your risk analyst inside any AI.
- **Headline:** Ask any AI about your risk.
- **Subline:** Claude, ChatGPT, Cursor. One line to connect.
- **Proof visual:** keep AI & MCP `T76sG`: the chat answer with a tool-call trace and AI logos, plus the copyable install line. Eyebrow: `MCP SERVER`. **Needs 3 Pen designs** (A: chat plus trace, B: logos into one install line, C: three ready prompts as cards).
- **Number:** **19 tools · 4 ready prompts** ("Protect me", "What if...", "Test my view", "Risk check-up").
- **Avoid:** agentic, LLM, endpoint, JSON-RPC, schema.

For Teams, Final CTA and Footer stay as they are. The Final CTA headline could be "Know what's coming. Be ready." Teams copy still says "Re-price the book": change it to "Re-run any what-if".

## Honesty rules (apply everywhere)
- No guaranteed profit. Protection "pays when it hurts" and is "the best cover for the price". It is not "always profitable".
- Read-only connectors: we never move money and keys never leave your wallet.
- You sign every trade. Autopilot only notifies and prepares quotes; nothing is signed on the server.
- Best mix and What-if dollar figures are model estimates. Label demo figures as a demo portfolio.
- Odds come from Polymarket and Kalshi (World too). Protection settles on Solana (Jupiter, Phoenix, World).
- Speed claim: say "under 10 ms" or "about 9 ms" (WASM median 8.6 ms), not a flat "8 ms".

## Sources checked
- Connectors: `backend/app/providers/portfolio/*` (16 `ConnectorSpec` keys).
- Engine: `docs/ARCHITECTURE.md` (WASM 20k paths 8.6 ms median, 7.7 min), `engine/README.md` (native 1.7 ms all cores, 5.7 ms one thread), `FULL_PATHS = 20000` in `frontend/src/lib/engine.ts`.
- Autopilot never trades: `backend/app/services/autopilot.py`. Hedges unsigned: `backend/app/services/hedge.py`.
- Best mix: `backend/app/services/best_mix.py`. Belief: `backend/app/services/belief.py`.
- MCP: `backend/app/mcp_server.py` (`MCP_TOOLS` = 19, `PROMPTS` = 4).
- $460 -> $2,000: `docs/PLATFORM_V3.md`.
