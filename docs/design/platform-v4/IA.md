# Platform v4: final structure (IA)

Design only. No code changed, nothing committed. This was built from `audit.md`, the three proposals (`ia-calm-home.md`, `ia-portfolio-centric.md`, `ia-question-centric.md`) and 5 persona reads. It needs the user's OK before any Pen work turns into code.

**In one line:** Today answers "Am I OK?" on one screen. Portfolio is the new home for everything you own. Future and Protect each do one job. Ask and Explore stay as they are. Everything else opens in a sheet.

---

## 0. Rules

1. **One question per tab.** The question is the page title (serif, 40 px).
2. **At most 4 main blocks per tab.** Today fits one 1440x900 screen.
3. **Each card lives on one page only.** Other pages link to it or open its sheet. They never copy it.
4. **Each number appears once per page.**
5. **Visual first.** Every block leads with a chart, gauge, bars, logo or photo. Captions are 8 words or fewer, 2 lines at most, no paragraphs.
6. **Only two ways to open things.**
   - **Sheet:** a 520 px drawer from the right on desktop, a 92% bottom sheet with a drag handle on mobile. Each sheet has a URL (`?sheet=holding&id=BTC`), so Back closes it. A sheet opened from inside another sheet replaces it and shows a back arrow.
   - **Page:** only Explore market detail, as today.
   - There are no popovers and no expanding rows. Tooltips are used only to define a word.
7. **Plain words everywhere.** Use the glossary below. The codebase can keep its internal names.

### Glossary (fixes the persona confusions)

| Old word | New on-screen words | Definition tooltip (dotted underline) |
|---|---|---|
| Bad case -$18.4k | **"Bad 90 days: -$18.4k"** plus a small "1 in 20" tag | "In 1 of 20 possible futures you lose this much or more by March." (= p5 of the 90-day sim) |
| Bad case $662 better / +$662 | **"$662 safer since Monday"**: green arrow and the word *safer* or *riskier*, never a bare +/- | - |
| Protected 49% | **"49% of your bad case covered"** | "Your cover pays back about half of what you'd lose in a bad 90 days." (= `hedgedShare`) |
| Autopilot | **Auto-protect**, caption "Watches odds. Alerts you or readies cover." | "It never moves money. You approve every trade." (actions are only `notify` and `prepare_protection`) |
| Trim BTC | **"Sell a bit of BTC"** ("Sell $2.1k BTC → USDC") | - |
| hedge / cover / perp / outcome token | **protection**; the venue logo (Jupiter, Phoenix) carries the detail | - |
| In that world | **"If that happens"** | - |
| 20,000 futures in 8 ms / 19 ms | **"Tested on 20,000 futures"**, with one mono chip showing the live measured time (`sim.elapsed_ms`). It appears only on Future block 4, and no fixed "8 ms" text appears anywhere. | - |
| Price your hunch | **"Try it on my money"** | - |
| Bets | **Predictions**, each tagged **"Protects NVDA"** (a hedge) or **"Your call"** (a punt) | - |
| Idle money could earn 7% | **"Idle SOL could earn ~7% staking"**, shown only when idle SOL exists (`stake_sol`) | - |
| Risk receipt / stamp / verify | **Proof of risk**: "Your risk, signed on Solana. Anyone can check." | - |
| Best mix / Rebalance / Mix steps / Plan | **Your plan** (one list). **Better mix** is only the *view* of weights on Portfolio, and its button opens the same plan. | - |
| Astrolabe, histogram | never named on screen | - |

### Today's verdict word (Priya: "tell me if I'm OK")

A dot and a word sit above net worth. The rule is computed client-side from data that already exists:
- **Steady** (green): no event in the next 7 days could cost more than 5% of net worth uncovered, and the top plan step gains less than 1% of net worth.
- **Worth a look** (bronze): otherwise.
- **Act soon** (red): an event that could cost more than 10% uncovered ends within 7 days.

Under the word is a "this week" line (Maya): **"This week: 2 events, both small"**, built from `timelineEvents` with ≤7 days.

---

## 1. Tabs and header

### Tabs

| # | Tab | Route | Icon (Phosphor) | Page title |
|---|---|---|---|---|
| 1 | Today | `/app` | HouseIcon | Am I OK? |
| 2 | **Portfolio** (new) | `/app/portfolio` | ChartPieSliceIcon | What do I own? |
| 3 | Future | `/app/future` | ChartLineUpIcon | What could happen? |
| 4 | Protect | `/app/protect` | ShieldCheckIcon | Am I covered? |
| 5 | Ask | `/app/ask` | SparkleIcon | unchanged |
| 6 | Explore | `/app/explore` | CompassIcon | unchanged |

**Redirects:**
- `/app/accounts` → `/app/portfolio?sheet=accounts`
- `/app/verify` → `/app/protect?sheet=proof`
- `/app/verify/:id` keeps the current public Verify page for shared links
- `/app/portfolio/:symbol` → `/app/portfolio?sheet=holding&id=:symbol`
- the old v2 aliases stay

### Header (desktop 1440)

- **Bar:** full-bleed, **24 px side padding**, 56 px tall, ink `#121110` with a 1 px bottom hairline. Today the header plus ticker is 96 px with 32 px padding.
- **Content:** uses the same 24 px gutters (content width 1392 at 1440). Above 1600 the header and content both cap at 1552 and centre, so their edges always line up.
- **Left:** wordmark at x=24, a 32 px gap, then the 6 tabs. Each tab is a 16 px icon plus a 14 px label with 24 px between tabs. The active tab gets a bronze 2 px underline and an `#E3C79A` label. The tabs span about x 150 to 740, and the 171 px empty gap is gone.
- **Right (about 232 px instead of 660, 4 items, 12 px apart):**
  1. **Search icon:** opens the existing ⌘K `CommandPalette` (holdings, markets, pages, actions). It shows a ⌘K hint on hover.
  2. **Bell:** the only place for notifications. It has 2 tabs, **Alerts** and **Auto-protect log**, plus a footer with "Edit rules" (opens the Auto-protect sheet), the Alerts to chat row (`ChatAlertsRow`) and the Solflare alerts row (`SolflareAlertsRow`). Data: `useAutopilot().notifications` (`/notifications`, `/autopilot/run`), `/notify/status`.
  3. **Wallet chip:** shows a short address when connected. When not connected it is a wallet icon only, with the tooltip "Connect to buy protection", so an IBKR-only user (Robert) sees no crypto label. It uses `WalletButton`.
  4. **Avatar menu:**
     - Accounts (the Accounts sheet)
     - Proof of risk (the Proof sheet)
     - Developers & MCP (`/app/developers`)
     - Alerts to chat
     - Load demo / Reset
     - Sign out
- **Ticker (`TickerTape`) and "2,088 live" (`useLiveCount`):** only on Explore and Explore detail, under the header.

---

## 2. Pages

Data hooks and endpoints are the ones that exist today. Nothing new is needed on the backend except where marked.

### 2.1 Today: "Am I OK?" (3 blocks, one screen)

Layout at 1440: row 1 is the hero (8 columns) and the next move (4 columns). Row 2 is Coming up (12 columns). Total height is about 780 px with no scrolling.

| # | Block | Lead visual | Caption | Click | Data |
|---|---|---|---|---|---|
| 1 | **Status hero** | Verdict dot and word, the "this week" line, a big serif net worth with a 24h change, and a 140 px **90-day mini cone** with 3 event pins. Under it, 3 chips: mini gauge **"49% covered"**, **"Bad 90 days -$18.4k · 1 in 20"**, **"Auto-protect on · 2 rules"**. One what-changed line with logo chips: **"$662 safer since Mon · mostly BTC"**. | "Your next 90 days" | Net worth → Portfolio. Cone → Future. Pin → Event sheet. Covered chip → Protect. Bad 90 days chip → Numbers sheet. Auto-protect chip → Auto-protect sheet. What-changed line → What changed sheet. | `usePortfolio` (`/portfolio`), `useLivePortfolio`, `/portfolio/history`; `useForecast` (WASM engine, `/risk/model`); `useRisk` (`/risk/events`) + `hedgedShare`; `useAutopilot` (`/autopilot/rules`); `useMonitorChanges` (`/monitor/changes`) |
| 2 | **Your next move** | One `DecisionCard`: the event photo or holding logo, a title ("Protect against a 2027 recession" / "Sell a bit of BTC"), and **cost and save on the card**: "Costs $1,189 · pays $13,213 if it happens", or "Free · bad 90 days $1.1k smaller". It also shows the venue logo (Jupiter / Phoenix / Trading 212) and a "You approve" pill. | "1 of 5 moves" | **Do it** → HedgeTicket (protect) or the Plan sheet step (sell). **Not now** → next card. **1 of 5** → Plan sheet. | `usePlan` (`/plan`, `PlanStep.cost_usd / payout_usd / gain_usd / venue`), `pickDeals` |
| 3 | **Coming up** | 5 `ComingUp` nodes, each with a photo, date, odds and **$ hit to you**. The biggest one carries a bronze **"Biggest risk"** tag. | "Events that move your money" | A node → Event sheet. | `timelineEvents` (`useForecast`) + `useRisk` events (`downside`) |

- **Nothing to do:** block 2 shows the gold compass and **"You're set. Next check-up Friday."**
- **Removed from Today** (see §4): plan summary, best deals, For you, the Auto-protect card, holdings, donut, accounts, Moving now, ticker and the 6-number row.

### 2.2 Portfolio (new): "What do I own?" (4 blocks)

| # | Block | Lead visual | Caption | Click | Data |
|---|---|---|---|---|---|
| 1 | **Where it sits** | 260 px `AllocationDonut` with the total in the centre and a **Class / Account** switch. To its right, an **account strip**: logo tile, value, % and sync dot for each account, then a **"+ Connect"** tile. | "$127k across 5 accounts" | Slice → filters block 2. Account tile → Account sheet. + Connect → Accounts sheet (connect view). | `usePortfolio` (`/portfolio` accounts + holdings), `alloc.ts`, `/accounts/{id}/sync` |
| 2 | **Holdings** | Tabs: All / Stocks / Crypto / Cash / Predictions. Each row has 5 columns: **logo and name · value · weight bar with % · today bar · "moved by" event thumbnail + shield if protected**. Sort by **value** (default) or **riskiest first**. The Cash tab has one highlighted row, "Idle SOL could earn ~7%", shown only when there is idle SOL. | "12 holdings" | Row → **Holding sheet**. Event thumbnail → Event sheet. Idle row → Idle money sheet. | `usePortfolio`, `useLivePortfolio` (live prices), `holdingRisks` (`derive.ts`), `useRisk` placed hedges, `useForYouData` (`/foryou`, `stake_sol`) |
| 3 | **Better mix** | Paired bars for the top 6 holdings, weight **now vs better**. Headline: **"Bad 90 days $2.8k smaller · same upside"**. | "Same upside, smaller bad case" | "See all 12" → Mix sheet. **"Make these moves"** → Plan sheet filtered to *Sell a bit*. | `/risk/best-mix` (`BestMixCard` data), `usePlan` rebalance steps |
| 4 | **Predictions & protection** | Cards with the market photo, your side, a P&L bar, the venue logo (Polymarket / Jupiter / Phoenix) and a tag, **"Protects NVDA"** or **"Your call"**. Hidden when you hold none. | "Predictions and protection you hold" | Card → Explore detail. "On Solana" link → Live cover sheet. | `usePortfolio` (Polymarket positions), `useCoverage` (`/coverage`), `PhoenixPositions` (`/phoenix/account`), `betLine` / `perpLine` / `isPerp` |

Header line above block 1: "Portfolio · synced 2 min ago" and **"+ Add account"** (opens `ConnectDialog`).

### 2.3 Future: "What could happen?" (4 blocks)

| # | Block | Lead visual | Caption | Click | Data |
|---|---|---|---|---|---|
| 1 | **Your money ahead** | The astrolabe painting at low opacity behind a full `ForecastCone` with event pins and a 30D / 90D / 1Y switch. Three end labels: **Good · Likely · Bad (1 in 20)**. | "Your likely range" | Pin → Event sheet. "All numbers" → Numbers sheet. | `useForecast` (`horizonsFor`), `useRisk` |
| 2 | **Try a future** | 5 event chips with photos and odds sliders. Tapping "Fed cuts in January" redraws the cone in block 1 as a bronze overlay. | "Tap what you think happens" | **"Say it in words →"** opens Ask with the text filled in. This is how Future and Ask split: Ask is words, Future is taps. The "What if you're right?" headline lives only on Ask. | `BeliefComposer` (chip mode), `useWhatIf` (WASM preview), `/markets/search/batch` |
| 3 | **If that happens** | `InThatWorld` "where it hits" bars by holding, the biggest hit as a big serif number, and one button **"Protect from $1,189"**. With no chips picked, it shows your biggest-risk event, the same event tagged on Today. | "Who wins, who loses" | A bar → Holding sheet. Button → Protect with that option already picked (`?option=<market_id>`). | `useWhatIf`, `useRisk` (`downside`, `badSide`), `peekBestQuote` (`/hedge/quote`) |
| 4 | **Tested on 20,000 futures** | `Histogram` of end values with the bad tail in red and **one live chip, e.g. "WASM · 11 MS"** (measured). | "Every future we ran" | **"Why the bad case?"** → Drivers sheet. | `baseSim` / `whatSim` from `useForecast`, `useEngine`, `/risk/simulate` (server fallback) |

- **Removed:** Best mix (moves to Portfolio), the Stamp receipt button (moves to the Proof sheet), the 6-number row (moves to the Numbers sheet), bad-tail drivers and the exposure map (move to the Drivers sheet).

### 2.4 Protect: "Am I covered?" (4 blocks)

| # | Block | Lead visual | Caption | Click | Data |
|---|---|---|---|---|---|
| 1 | **Coverage** | `CoverageGauge` at 49% and `ProtectionBars` showing the bad 90 days **before and after**. A cover switch: Auto / 25 / 50 / 100%. Three numbers: **You pay · Pays back · Upside kept**. | "Half your bad case is covered" | "?" → How it works sheet. | `useRisk` (`coveredNow`, `protectedUsd`), `/plan` metrics |
| 2 | **Options** | 4 rows, each with an event photo, odds, cost, a payout bar and the **Jupiter or Phoenix logo**. The top row is tagged **"Best for the price"**. | "Best cover for the price first" | Row → fills block 3. Photo → Event sheet. | `/risk/events`, `bestQuote` (`/hedge/quote`) |
| 3 | **Your protection** | Pay → get bars: **"Pay $1,189 → get $13,213"**, with the condition line **"Pays only if a recession is called by Dec 2027"**. A **Protect** button and an **"Auto-protect watches it"** toggle. A small "Prediction / Perp" switch. | "Costs less than it saves in a bad case" | Protect → `HedgeTicket` (`/hedge/transaction`), or `NoWalletDialog` if no wallet is connected. The toggle creates an `odds_move` rule (`/autopilot/rules`). | `useExecuteHedge`, `outcomesFromQuote` |
| 4 | **Status strip** (3 cells) | **Auto-protect** (shield and "2 rules on"), **Live on Solana** (Jupiter and Phoenix logos with "2 positions · $1.2k"), **Proof of risk** (stamp icon and "last signed 2 days ago"). | - | Each cell → Auto-protect / Live cover / Proof sheet. | `useAutopilot`, `useCoverage` (`/coverage`), `/attest/history` |

- **Removed:** the Notifications card (now in the bell), the Auto-protect card (now a strip cell), the How it works tiles (now a sheet), and the receipts card (now the Proof sheet).
- Solana stays visible in two places: venue logos on every option, and the "Live on Solana" cell. That covers the judge without a crypto block for Robert.

### 2.5 Ask and Explore: unchanged

- **Ask:** same content.
  - Its answers can now open the Plan, Event and Holding sheets.
  - It is the only place with the "What if you're right?" headline.
- **Explore:** same content, plus the ticker and the "2,088 live" count, which move here from the header.
  - Today's "Moving now" rail is dropped, because Explore's trending grid already covers it.
- **Explore detail:** unchanged.
  - Optional, only with the user's OK: if-YES / if-NO bars per holding instead of the text.

### 2.6 Off the tab bar

- **Developers & MCP:** a page reached from the avatar menu, unchanged.
- **Onboarding** (`/app/connect`): unchanged.
- **Verify:** the Proof sheet, plus the public `/app/verify/:id` page.

---

## 3. Sheets (each built once, one shared `Sheet` shell)

| Sheet | Opened from | Content (top to bottom, visual first) | Data |
|---|---|---|---|
| **Plan** `?sheet=plan` | Today next move ("1 of 5"), Portfolio "Make these moves", Holding sheet, Ask | A stacked bar of the bad 90 days today → after all moves, with upside kept; filter chips **All · Safer · Grow**; one `DecisionCard` per step with a type icon (shield = protect, scissors = sell a bit, sprout = grow), cost + save, venue logo, Do it / Not now; footer **"Do all 5"** | `usePlan` (`/plan`, `stack_bad_case_usd`), `RebalanceSheet` (step view), HedgeTicket; the Grow steps are the old "Where it could grow" items (`/foryou`) |
| **Event** `?sheet=event&id=` | Today Coming up, cone pins, Holding sheet, Protect option photo, Portfolio thumbnail | Photo header and odds with a 30-day `OddsChart`; "Where it hits you" bars by holding; **"Protect for $X"**; **"Try it on my money"** (→ Future with the chip set); "Open market" (→ Explore detail) | `/markets/{id}`, `/markets/{id}/history`, `useRisk` |
| **What changed** `?sheet=changes` | Today hero line | Driver chips with logos, before/after bars per driver, a 7-day timeline | `useMonitorChanges` |
| **Holding** `?sheet=holding&id=` | Portfolio rows, where-it-hits bars, ⌘K, Ask | **4 sections:** (1) logo, value, weight, 30-day sparkline, the accounts that hold it; (2) **What moves it**: 3 event cards ("-$4,100 if yes"); (3) **Its protection**: a share-of-bad-case bar (now vs protected), then the current cover or the best option as Pay → get + Protect + Auto-protect toggle; (4) **Try a future**: 2 preset chips ("BTC -20%") with an instant result bar and "Open in Future". Footer: Sell a bit (if a plan step exists) · Open market | `usePortfolio`, `holdingRisks`, `useLivePortfolio`, `/portfolio/history`, `useWhatIf({ preview: true })`, `peekBestQuote` |
| **Mix** `?sheet=mix` | Portfolio Better mix | Now vs better bars for all 12, a "+$X expected" number, "Make these moves" (→ Plan sheet, Sell filter) | `/risk/best-mix` |
| **Accounts / Account** `?sheet=accounts` / `?sheet=account&id=` | Portfolio + Connect, account tile, avatar, `/app/accounts` | **Connect view:** the 14-logo `ConnectOptions` grid, watch an address, CSV, manual. **Account view:** its holdings, Resync, Remove, Phoenix positions | `/accounts/providers`, `/accounts/connect`, `/accounts/import-csv`, `/accounts/manual`, `/accounts/{id}`, `/accounts/{id}/sync` |
| **Idle money** `?sheet=idle` | Cash row | Staking options with an APY bar and a "Stake" button | `/foryou`, `/foryou/stake` |
| **Numbers** `?sheet=numbers` | Today "Bad 90 days" chip, Future "All numbers" | 6 big numbers as bars: good, likely, bad (1 in 20), chance of losing 10%+, chance of a 20% dip, protected | `useForecast` (`p5..p95`, `prob_loss_10pct`, `prob_drawdown_20`) |
| **Drivers** `?sheet=drivers` | Future "Why the bad case?" | Tab **What drives it** (bars per holding and event); tab **Event × holding map** (heatmap) | `baseSim` tail drivers, `useRisk` |
| **How it works** `?sheet=how` | Protect "?" | The existing 3 `HowItWorks` tiles as 3 visuals: you pay → it pays if → you keep the upside | static |
| **Auto-protect** `?sheet=autopilot` | Today chip, Protect strip, toggle "Edit rules", bell footer | The existing `AutopilotSheet` with `RuleRow`s. Its top line reads **"Alerts you or readies protection. You approve every trade."** | `useAutopilot` (`/autopilot/rules`, `/autopilot/run`) |
| **Live cover on Solana** `?sheet=onchain` | Protect strip, Portfolio Predictions "On Solana" | `OnChainCoverage` + `PhoenixPositions`, Connect wallet, `PhoenixSetup` | `useCoverage` (`/coverage`), `/phoenix/*` |
| **Proof of risk** `?sheet=proof` | Protect strip, avatar, `/app/verify` | "Your risk, signed on Solana. Anyone can check." A **Sign today's risk** button (`AttestDialog`), a list of past proofs, and a paste-to-verify field | `/attest`, `/attest/history`, `/attest/verify`, `/attest/verify/{sig}` |

These overlays stay as they are: `HedgeTicket`, `CommandPalette`, `NoWalletDialog`, `Chat`, `ShareProtection`.

---

## 4. Where every current card goes

| Current place → card | New home |
|---|---|
| Today 1 · greeting + account logos + Add account | Greeting → a small line above the Today hero. Logos and Add → Portfolio block 1 and its header |
| Today 2 · What changed | Today hero line → What changed sheet |
| Today 3 · Net worth + cone + 6 numbers | Today hero (mini cone, 3 chips) · full cone → Future 1 · 6 numbers → Numbers sheet |
| Today 4 · Plan summary | Plan sheet header bar |
| Today 5 · Your best deals (3 cards) | Today next move (1 card) → Plan sheet |
| Today 6 · For you: grow / your bets / idle money | Plan sheet "Grow" · Portfolio block 4 · Cash row → Idle money sheet |
| Today 7 · Coming up | Today block 3 (unchanged visual) |
| Today 8 · Auto-protect card | Today chip + Protect strip → Auto-protect sheet |
| Today 9 · Holdings table | Portfolio block 2 |
| Today 10 · Allocation donut | Portfolio block 1 |
| Today 11 · Accounts list | Portfolio block 1 account strip |
| Today 12 · Moving now | dropped (Explore trending covers it) |
| Header ticker + live count | Explore only |
| Future · Stamp receipt button | Proof sheet |
| Future · cone + 6 numbers | Future 1 (3 labels) + Numbers sheet |
| Future · belief composer | Future 2 (taps); words → Ask |
| Future · In that world | Future 3 "If that happens" |
| Future · histogram | Future 4 |
| Future · bad-tail drivers + exposure map | Drivers sheet |
| Future · Best mix | Portfolio block 3 + Mix sheet |
| Protect · gauge + before/after | Protect 1 |
| Protect · options | Protect 2 |
| Protect · chosen cover | Protect 3 (+ Auto-protect toggle) |
| Protect · On-chain coverage | Protect strip → Live cover sheet |
| Protect · How it works tiles | How it works sheet |
| Protect · Auto-protect card | Protect strip cell |
| Protect · Notifications card + chat / Solflare alerts | Bell (Alerts tab + footer rows) |
| Protect · Risk receipts | Proof sheet |
| `/app/accounts` page | Accounts sheet (redirect) |
| `/app/verify` page | Proof sheet; `/app/verify/:id` public page stays |
| `/app/developers` | unchanged page, from the avatar menu |
| Explore detail "Pay → get" ticket, Ask, Explore, Onboarding | unchanged |

**Check:** each card is on one page only. Pay → get appears only on Protect 3 and inside sheets, weights only on Portfolio, market cards only on Explore, and the cone (full) only on Future. The 90-day strip on Today is its mini form and links to Future.

### Every feature within 2 clicks

| Feature | Path |
|---|---|
| Am I OK | Today (0 clicks) |
| Asset weight | Portfolio (1 click) |
| Worst event | Today "Biggest risk" tag (0) → Event sheet (1) |
| Suggestion with cost vs save | Today next move (0) |
| "Fed cuts in January" | Future chips (1) or Ask (1) |
| Auto-protect | Today chip (1) |
| Connect an account | Portfolio + Connect (2) or avatar (2) |
| Recession odds | Explore (1) or ⌘K (1) |
| On-chain cover | Protect strip (2) |
| Proof | avatar (2) |
| MCP | avatar (2) |
| Notifications | bell (1) |

---

## 5. Mobile (390)

- **Top bar (52 px, 16 px padding):** logo, then on the right **Ask** (sparkle), search, bell and avatar. The wallet moves into the avatar menu, the Protect hero and `HedgeTicket`.
- **Bottom bar (64 px):** 5 tabs at about 78 px each: **Today · Portfolio · Future · Protect · Explore**. Explore stays one tap away (Dev, the judge). Ask moves up to the top bar because 6 tabs were too tight (Robert).
- **Sheets:** bottom sheets at 92% height with a drag handle. Back closes them.
- **Today (about 1.3 screens):**
  - verdict and net worth
  - a 120 px mini cone
  - the 3 chips in a sideways scroll
  - the what-changed line
  - the next-move card
  - Coming up as swipe cards
- **Portfolio (about 2.2 screens):**
  - total and a 140 px donut side by side
  - a sideways row of account tiles ending in "+ Connect"
  - holdings rows with logo, name, value and weight bar (the today bar and the event column move into the Holding sheet)
  - Better mix as the top 4 bar pairs
  - Predictions as swipe cards
- **Future (about 2.5 screens):** cone, chips row, where-it-hits bars, histogram.
- **Protect (about 2 screens):** gauge, selected protection, options as swipe cards, strip as 3 stacked rows.
- **Height targets:** no tab over 2.5 screens. Today is 3,750 px now (about 4.4 screens).

---

## 6. First visit and empty states

| State | What the user sees |
|---|---|
| First visit | Onboarding at `/app/connect`, unchanged (with "Try a sample portfolio") |
| Today, no accounts | A painting, **"Connect your money"** over a faded cone, 6 logo tiles + "See all 14", "Try a sample portfolio". Coming up shows world events without $ hits, so the page is never blank. |
| Portfolio, no accounts | A grey donut outline and the 14-logo connect grid inline, plus "Watch any wallet address" |
| Future, no accounts | Runs on an example $10k mix, with a bronze **"Example"** tag on the cone |
| Protect, no accounts | Gauge at 0%, "Add holdings to see your bad case" |
| Demo loaded | One line under the header: "Sample portfolio · Connect yours" |
| No predictions | Portfolio block 4 is hidden (no empty card); the Holdings Predictions tab is hidden |
| No protection | Shield column empty; Protect 1 at 0% with the best option already picked |
| Nothing to do | Today block 2: gold compass + "You're set. Next check-up Friday." |
| Syncing | Skeleton bars (`Skeleton`), a pulsing dot on the account tile |
| Sync error | Amber dot on the account tile + "Resync" |
| Watch-only address | Everything shows; Protect buttons open `NoWalletDialog` |
| Ask, Explore | Fully usable without accounts |

---

## 7. Persona scores and why this synthesis

| Persona | calm-home | portfolio-centric | question-centric |
|---|---|---|---|
| Maya, 29, nurse (phone, new to markets) | **8** | 6 | 7.5 |
| Dev, 34, crypto native | **8.5** | 8 | 7 |
| Robert, 61, retired (IBKR) | **8.5** | 7 | 8 |
| Priya, 41, PM (2 min a week) | **8.5** | 6.5 | 7.5 |
| Hackathon judge | 8 | **8.5** | 7 |
| **Average** | **8.3** | 7.2 | 7.4 |

**Base:** calm-home, which won 4 of 5 personas. It has a one-screen Today with status chips, one next move, "You're set", and sheets with their own URLs.

**Grafted in:**
- **From portfolio-centric (judge 8.5, Dev 8):**
  - the **Holding sheet**, rated the best idea by Priya, Dev and the judge and trimmed from 6 sections to 4
  - venue logos on options and predictions
  - the **"Protects NVDA" / "Your call"** tags
  - the **"Auto-protect watches it"** toggle on the cover
  - Future's chips placed high on the page
- **From question-centric:**
  - plain question titles per tab
  - Today's 3-block calm
  - a visible **"Live on Solana"** cell
  - the "this week" angle via the week line

**Persona confusions and their fixes:**

| Confusion | Fix |
|---|---|
| "Bad case" undefined | "Bad 90 days · 1 in 20" plus a tooltip, everywhere |
| Sign of +$662 | "safer / riskier" words |
| 49% of what | "49% of your bad case covered" |
| "Autopilot" unclear | Renamed "Auto-protect", with "you approve every trade" |
| Cost missing on the suggestion card | Cost + save + venue + "You approve" on the card |
| Plan / mix / rebalance overlap | One Plan with step types; Better mix is only a view |
| What-if in two places | Future = taps, Ask = words; the headline only on Ask |
| 8 ms vs 19 ms | One live chip, measured |
| Four ways to open things | Sheet or page only |
| Holding opened as a page vs Event as a sheet | Both are sheets |
| Explore off the mobile bottom bar | Explore kept in the bottom bar |
| 6 cramped mobile tabs | 5 tabs + Ask on top |
| Busy holdings table | 5 columns, no risk dots, no Money/Risk toggle; value sort by default |
| Wallet chip for non-crypto users | Icon-only until connected |
| Receipts meaningless | "Proof of risk" + one line, out of the main flow |
| "Hunch" / "Bets" sound like gambling | "Try it on my money", "Predictions" |
| Idle 7% unclear | Labelled SOL staking, shown only if idle SOL exists |
| Header width left open | Decided: full-bleed with 24 px gutters, as the brief asks |

---

## 8. Pen design brief (4 packages)

**Shared rules for every package:**
- Place frames only inside your assigned canvas area. Never move or edit other frames.
- Desktop frames are 1440 wide and use 24 px gutters. Mobile frames are 390 wide.
- Use real demo data: Maya, $127,258, 12 holdings, 5 accounts.
- Brand:
  - colours: ink `#121110`, bronze `#c69a5b`, gold `#E3C79A`
  - serif numbers, mono eyebrows
  - paintings and gold objects from `frontend/public/assets/{paintings,objects,categories}`
  - one hero object per page
- Copy: captions ≤ 8 words; glossary words only; no hover glow; no fake badges.
- Reuse the App v3 components:
  - Forecast Cone `t9wbSn`, Decision Card `n6QIzs`, Belief Composer `GCV4o`, Rule Row `Rd7di`
  - Protection Bars `sFYXX`, Coverage Gauge `Ej757`, Coming Up Node `X5v5tu`
  - App v2 visuals (Home `T21TIX` holdings rows, donut, Markets `Fw3Dp` cards)
- Each package ends with a screenshot of every frame, checked against §0 (≤ 4 blocks, captions ≤ 8 words, each number once).

### Package 1: Shell, header, Today and shared components
1. **"v4 Components" board:**
   - Header (1440x56, full-bleed, 24 px padding): logo, 6 tabs (active plus default state), search icon, bell with badge, wallet chip (connected and icon-only), avatar
   - avatar menu
   - bell popover (Alerts / Auto-protect log tabs and footer rows)
   - the **Sheet shell**: 520 px right drawer with title, back arrow and close, plus the 390 bottom sheet with a drag handle
   - verdict pill (Steady / Worth a look / Act soon)
   - status chip (mini gauge, bad 90 days with "1 in 20", Auto-protect)
   - the glossary tooltip (dotted-underline term)
   - **Decision Card v4**: type icon, cost + save, venue logo, "You approve", Do it / Not now, "1 of 5"
   - Coming Up Node with a "Biggest risk" tag
   - live-ms chip
2. **Today 1440x900, demo data:** hero (verdict, week line, net worth, 90-day mini cone with 3 pins, 3 chips, what-changed line), next-move card, Coming up row. It must fit 900 px.
3. **Today variants:** "You're set" (compass) and "Act soon" (red verdict, the next move is protect).

### Package 2: Portfolio and the Holding sheet
1. **Portfolio 1440:**
   - header line with "+ Add account"
   - block 1: donut with Class / Account switch, account strip, + Connect tile
   - block 2: holdings, 5 columns, tabs, sort menu, Cash tab with the idle SOL row
   - block 3: Better mix paired bars, "Make these moves"
   - block 4: Predictions & protection cards with "Protects NVDA" / "Your call" tags and venue logos
2. **Portfolio slice selected:** Crypto filtered.
3. **Holding sheet (BTC) 520 wide over Portfolio:** the 4 sections (header + sparkline + accounts; What moves it, 3 event cards; Its protection with share bar + Pay → get + Protect + Auto-protect toggle; Try a future with 2 chips + result bar) and the footer actions.
4. **Holding sheet (VWRL)** with no protection yet: best option shown.

### Package 3: Future, Protect and the Auto-protect sheet
1. **Future 1440:**
   - block 1: astrolabe + full cone with pins, 30D/90D/1Y, Good / Likely / Bad (1 in 20) labels, "All numbers"
   - block 2: Try a future chips + sliders, "Say it in words →"
   - block 3: If that happens, where-it-hits bars, biggest hit number, "Protect from $1,189"
   - block 4: histogram with live-ms chip, "Why the bad case?"
2. **Future with a chip active:** bronze overlay on the cone, block 3 updated.
3. **Protect 1440:**
   - block 1: gauge "49% of your bad case covered", before/after bars, Auto/25/50/100, 3 numbers, "?"
   - block 2: 4 options with Jupiter/Phoenix logos, "Best for the price"
   - block 3: Pay $1,189 → get $13,213, "Pays only if ...", Protect, Auto-protect toggle, Prediction / Perp switch
   - block 4: status strip (Auto-protect · Live on Solana · Proof of risk)
4. **Auto-protect sheet** (520): top line "Alerts you or readies protection. You approve every trade.", Rule Rows, add rule.

### Package 4: Other sheets, mobile and empty states
1. **Sheets (520 each):**
   - Plan (stacked bar + All/Safer/Grow + 5 Decision Cards + "Do all 5")
   - Event (photo, odds chart, where-it-hits bars, Protect for $X, Try it on my money, Open market)
   - What changed
   - Mix
   - Accounts (connect view with 14 logos) and Account
   - Idle money
   - Numbers
   - Drivers (2 tabs)
   - How it works
   - Live cover on Solana
   - Proof of risk
2. **Mobile 390:**
   - Today (top bar with Ask, 5-tab bottom bar; about 1.3 screens) and Portfolio (about 2.2 screens)
   - Holding as a bottom sheet
   - Plan as a bottom sheet
3. **Empty states:**
   - Today with no accounts (painting, faded cone, logo tiles, sample button)
   - Portfolio with no accounts (grey donut + connect grid + watch address)
   - Future "Example" tag
   - Protect 0%
   - the demo line "Sample portfolio · Connect yours"
