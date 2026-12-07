# Platform v4 IA: "Calm home + drill-down"

Angle: Today answers one question, "am I OK?". Everything else is one click deeper, in a sheet or a detail page.
A new Portfolio tab is the single home for assets, weights, allocation and accounts.
Input: `audit.md` (Today 12 blocks / 4.3 screens / ~30 cards; header 660 px right cluster; 13 duplicate groups).

## 0. Rules this structure follows

| Rule | Meaning |
|---|---|
| One question per tab | the page header *is* the question |
| Max 4 primary blocks | Today fits one 1440x900 screen with no scrolling |
| Each number once per page | other places link to it, never repeat it |
| One home per feature | the plan, protection, Autopilot, notifications, accounts and receipts each live in exactly one place |
| Visual leads, caption follows | every block = 1 visual + caption of 8 words max |
| Depth on click | expert views (exposure map, drivers, full mix) only open on click |
| One hero object per page | a gold object or painting, once, never as filler |

Two overlay types, used consistently:
- **Sheet**: right drawer, 520 px on desktop; bottom sheet at 92% height on mobile. Used for actions and short detail. URL-addressable (`?sheet=plan`), so Back closes it.
- **Detail page**: full route, used for deep content (market `/app/explore/:id`, holding `/app/portfolio/:id`).

## 1. Tab bar

| # | Tab | Route | Icon (phosphor) | Its one question |
|---|---|---|---|---|
| 1 | Today | /app | HouseIcon | Am I OK, and what next? |
| 2 | **Portfolio** (new) | /app/portfolio | ChartPieSliceIcon | What do I own? Is the mix right? |
| 3 | Future | /app/future | ChartLineUpIcon | What could happen to my money? |
| 4 | Protect | /app/protect | ShieldCheckIcon | Am I covered if it goes wrong? |
| 5 | Ask | /app/ask | SparkleIcon | What if I'm right? (unchanged) |
| 6 | Explore | /app/explore | CompassIcon | What is the world betting on? (unchanged) |

The order follows the user's flow: me now, what I own, what could happen, cover it, then ask and browse.

## 2. Header (desktop 1440)

| Item | Now | v4 |
|---|---|---|
| Container | 1440 max, 32 px padding, content 1376 wide | **1200 max, centred, 24 px padding**: about 120 px margins each side at 1440. Header and content share this one container |
| Height | 60 + 36 ticker = 96 | **56**. The ticker shows on Explore only (the "2,088 live" count moves there too) |
| Left | logo + 5 tabs, then a 171 px dead gap | logo, 24 px gap, 6 tabs (icon + label, active = gold underline) |
| Right | 6 items, 660 px (320 px search) | **4 items, about 260 px**: search icon (opens a command palette for holdings, markets and pages; Cmd-K), bell, wallet chip (short address with Solana logo, or "Connect wallet"), avatar |
| Bell | alerts, plus a duplicate on Protect and Today | the **only** notification home: a drawer with alerts, an Autopilot activity feed, and a "Rules" link to the Autopilot sheet |
| Avatar menu | Accounts, Developers | Accounts (links to Portfolio > Accounts), Receipts and Verify, Developers & MCP, Notification settings, Load demo / reset, Sign out |

## 3. Tabs, block by block

### 3.1 Today: "Am I OK, and what next?" (3 blocks, one screen)

| # | Block | Lead visual | Caption (max 8 words) | Opens on click |
|---|---|---|---|---|
| 1 | **Status hero** | big serif net worth $127,258, 24h delta, **90-day future strip** (slim cone, 140 px tall, 3 event pins) | "Your next 90 days, 20,000 futures" | net worth goes to **Portfolio**; strip goes to **Future**; a pin opens the **Event sheet** |
| 1a | (in the hero) What changed | one line with logo chips: "Bad case $662 better, mostly BTC" | - | **What changed sheet**: driver chips, before/after bars, 7-day timeline |
| 1b | (in the hero) status chips | 3 chips: Protected 49% (mini gauge), Autopilot (2 rules on), Bad case -$18.4k | - | Protect; Autopilot sheet; Future |
| 2 | **Your next move** | ONE Decision Card (logo to logo, before/after bars) | "Trim BTC: bad case $1.1k better" | "Show me" opens the **Plan sheet** at that step; "1 of 5" opens the whole plan; "Not now" shows the next deal |
| 3 | **Coming up** | 5 event nodes in a row: photo, date, odds, your $ impact | "Events that move your money" | node opens the **Event sheet** |

The bad-case figure shows once (chip 1b). The Decision Card shows the *improvement*, which is a different number.
All-done state: Block 2 becomes the gold compass with "You're set. Next check-up Friday."

**Plan sheet** (the one home of the plan): headline gain bar (bad case now vs after, upside kept), cost; the 5 deals as stacked Decision Cards; each deal expands into its ticket (trim amount, or pay to get bars for a cover), with Do it / Not now, and "Do all 5".

**Event sheet** (shared by Today, Future pins and Protect options): event photo, odds with sparkline, a "where it hits your holdings" bar list, then "Protect for $X" (goes to Protect with that option chosen) and "Full market" (goes to the Explore detail page).

### 3.2 Portfolio (new): "What do I own? Is the mix right?" (4 blocks)

| # | Block | Lead visual | Caption | Opens on click |
|---|---|---|---|---|
| 1 | **Allocation hero** | donut (Stocks / Crypto / Cash / Bets), total in the centre; toggle by class / account | "Where your $127k sits" | a slice filters block 2 |
| 2 | **Holdings** | tabs All, Stocks, Crypto, Cash, Bets; rows: logo, value, 24h day bar, weight bar, thumb of the event that moves it | "12 holdings, 5 accounts" | row opens the **Holding detail** page; event thumb opens the Event sheet |
| 3 | **Better mix** | paired bars, weight now vs better, for the top 6 holdings, plus "+$2.8k better bad case, same upside" | "Same upside, smaller bad case" | **Mix sheet** with all 12 bars; "Rebalance" opens the Plan sheet filtered to the mix steps (one plan, no second list) |
| 4 | **Accounts** | row of logo tiles: value, % of total, sync dot; a "+ Connect" tile | "5 accounts connected" | tile opens the **Account sheet** (its holdings, Resync, Remove); "+" opens the **Connect sheet** |

Inside block 2 (nothing lost from Today's "For you" card):
- **Bets tab**: your prediction positions, with 4 stats on top (in play, could win, at risk, ends soon). The "Where it could grow" ideas appear as one row at the end, "3 bets that fit your view", which opens Explore filtered to "For your holdings".
- **Cash tab**: one highlighted row, "Idle $4,200, could earn 7%". It opens the **Idle money sheet** (staking options, Do it).

**Holding detail** (`/app/portfolio/:id`): price chart; weight now vs better; events that move it (photo, odds, $ impact bars); which account holds it; whether it is protected; Trim / Protect buttons.

**Connect sheet**: the onboarding grid (Brokers / Wallets / Exchanges tabs, 14 logos), watch an address, CSV, type it in. It replaces the /accounts page; `/app/accounts` redirects to `/app/portfolio?sheet=connect`.

### 3.3 Future: "What could happen to my money?" (4 blocks)

| # | Block | Lead visual | Caption | Opens on click |
|---|---|---|---|---|
| 1 | **Forecast hero** | the astrolabe, a full cone with event pins, 30D / 90D / 1Y tabs, **3** numbers (expected, good, bad) | "20,000 futures in 8 ms" | pin opens the Event sheet; "More numbers" opens a popover with -10%, 20% dip, protected |
| 2 | **What if you're right?** | Belief Composer + 5 event chips (images); the cone above redraws live (WASM) | "Say what you think. See your money." | "Price it" goes to Ask with the belief filled in |
| 3 | **In that world** | biggest risk -$13,913 + "where it hits" bars (5) | "Your worst likely event" | "Protect for $1,189" goes to Protect with that option chosen (the pay/get bars live only there) |
| 4 | **All 20,000 futures** | histogram, with "19 ms" chip | "Every future we ran" | **See why sheet**: bad-tail drivers (4 bars) and the exposure map heatmap (expert view) |

Moved out: Best mix goes to Portfolio block 3; the "Stamp receipt" button goes to the Receipts sheet.

### 3.4 Protect: "Am I covered if it goes wrong?" (3 blocks + 1 status row)

| # | Block | Lead visual | Caption | Opens on click |
|---|---|---|---|---|
| 1 | **Coverage hero** | 49% gauge + before/after bad-case bars; cover selector Auto / 25 / 50 / 100% | "Pays when it hurts most" | "On Solana" line (Jupiter, Phoenix logos, "3 covers live" or "Connect wallet") opens the **On-chain sheet** |
| 2 | **Options** | 4 rows: event photo, odds, cost, payout bar | "Best cover for the price" | row selects block 3; photo opens the Event sheet |
| 3 | **Your cover** | Pay $1,189 to get $13,213 bars, then Protect button; "Hedge with a perp" as a second tab | "Costs less than it saves" | (i) opens the **How it works sheet** (the 3 tiles: pay once, event decides, you get) |
| 4 | **Autopilot row** (one line, no card) | telescope icon, "2 rules on, checked 4 min ago" | - | opens the **Autopilot sheet** (as today: When / Then, Your rules) |

Removed as duplicates: the Notifications card (the bell owns it) and the Autopilot card (now the row above).
Receipts card: becomes a "Proof on Solana" link in the hero footer, which opens the **Receipts sheet**: Stamp today's risk, past receipts, Verify any receipt (paste an ID).

### 3.5 Ask and Explore: kept as they are

- Ask: no change (Price your hunch, 3 tiles, Analyst chat). Analyst answers can open the Plan, Event and Holding sheets.
- Explore: no change. It gains the ticker and the "2,088 live" count from the header. Explore detail gets two light touches: "What it means for you" turns into if-YES / if-NO bars per holding (no text rows), and "How it resolves" folds into an expander.

### 3.6 Off the main nav

| Page | Reached from | Change |
|---|---|---|
| Developers & MCP | avatar menu, footer | none |
| Verify | Receipts sheet; public `/verify/:id` for shared links | in-app it becomes part of the Receipts sheet |
| Onboarding `/app/connect` | first visit with no accounts | none (strong) |

## 4. Where every audit card goes (nothing lost, no duplicates)

| Audit card | Was | v4 home |
|---|---|---|
| Greeting + logo stack + Add account | Today 1 | Today hero (greeting line only); logos go to Portfolio Accounts |
| What changed | Today 2 | Today hero line, which opens the What changed sheet |
| Net worth + cone | Today 3 | Today hero (90-day strip); full cone on Future 1 |
| 6 stat cells | Today 3, Future 3 | Future 1 (3 numbers + popover) |
| Plan summary | Today 4 | Plan sheet header |
| Best deals (3 Decision Cards) | Today 5 | Today 2 (one card) and the Plan sheet (all) |
| For you: growth ideas | Today 6 | Portfolio Bets tab row, which goes to Explore "For your holdings" |
| For you: your bets | Today 6 | Portfolio Bets tab |
| For you: idle money | Today 6 | Portfolio Cash tab row, which opens the Idle money sheet |
| Coming up | Today 7 | Today 3, with the Event sheet |
| Autopilot card | Today 8, Protect 7 | Protect 4 row and the Autopilot sheet; status chip on Today |
| Holdings table | Today 9 | Portfolio 2 and the Holding detail page |
| Allocation donut | Today 10 | Portfolio 1 |
| Accounts list, /accounts | Today 11, /accounts | Portfolio 4, Account sheet, Connect sheet |
| Moving now | Today 12 | Explore (movers already live there) |
| Ticker | most pages | Explore only |
| Future header + Stamp | Future 1 | Future 1 hero; stamping goes to the Receipts sheet |
| Belief composer | Future 2 | Future 2 |
| In that world | Future 4 | Future 3 (pay/get bars only on Protect) |
| Histogram | Future 5 | Future 4 |
| Bad-tail drivers | Future 6 | See why sheet |
| Best mix | Future 7 | Portfolio 3 and the Mix sheet |
| Exposure map | Future 8 | See why sheet; per holding, on the Holding detail page |
| Protect overview + cover selector | Protect 1-2 | Protect 1 |
| On-chain coverage | Protect 3 | Protect 1 line and the On-chain sheet |
| Options table | Protect 4 | Protect 2 |
| Selected (pay/get) | Protect 5 | Protect 3 |
| How it works tiles | Protect 6 | How it works sheet |
| Notifications card | Protect 8 | bell drawer |
| Risk receipts, Verify | Protect 9, /verify | Receipts sheet; public /verify/:id |
| Developers | avatar | avatar menu (unchanged) |

## 5. Mobile (390)

- **Top bar** (52 px): logo; on the right, Ask (sparkle), bell, avatar. The wallet chip moves into the avatar menu and into Protect's hero.
- **Bottom tabs (5)**: Today, Portfolio, Future, Protect, Explore. Ask stays one tap away through the sparkle, which opens the full Ask page.
- **Sheets** become bottom sheets with a drag handle, at 92% height; detail pages push in.
- **Today** (about 1.2 screens): hero (number, delta, strip 120 px, What changed line, 3 chips in a horizontal scroll), then the next-move card, then Coming up as a horizontal snap row.
- **Portfolio**: donut (200 px) with the legend below; holdings tabs as a scroll row; rows show logo, value and weight bar (the day bar is hidden); Better mix shows the top 4; Accounts as a horizontal tile row.
- **Future**: cone, composer, In that world, histogram (the See why sheet keeps the heatmap for tablet and up; on mobile it shows the drivers bars).
- **Protect**: gauge, options as swipe cards, your cover, Autopilot row.
- Target height: no tab above 2.5 screens (now 3.3 to 3.9 for Today, Future and Protect).

## 6. First-time / no-accounts state

| Where | Shows |
|---|---|
| First visit | `/app/connect` onboarding (unchanged): painting, 3 steps, connector grid, watch address, CSV, demo chips |
| Today, no accounts | hero becomes "Connect your money" over a ghost cone ("Your future appears here"), with the 14-logo grid opening the Connect sheet and a "Try a sample portfolio" link. Blocks 2 and 3: Coming up still shows the top world events (no $ impact) |
| Portfolio, no accounts | the Connect sheet content inline, plus "watch any wallet address" |
| Future / Protect, no accounts | a ghost visual + "Try with a sample portfolio" (loads the demo) |
| Ask / Explore | fully usable without accounts |
| Syncing | skeleton bars in each block; Accounts tiles show a spinning sync dot |

## 7. Numbers once per page (check)

| Page | Its numbers |
|---|---|
| Today | net worth, 24h delta, what-changed delta, protected %, bad case, next-move gain, event odds and impact |
| Portfolio | total, class %, per-holding value and weight, better-mix gain, account values |
| Future | expected, good, bad, biggest risk, histogram |
| Protect | coverage %, bad case before and after, cost and payout of the chosen cover |

Feature reachability: plan (Today 2), protection (Protect), Autopilot (Protect row, Today chip, bell), best mix / rebalance (Portfolio 3), what changed (Today hero), on-chain coverage (Protect hero), receipts / verify (Protect hero, avatar), developers / MCP (avatar), accounts / connect (Portfolio 4, avatar), notifications (bell). All reachable within 2 clicks.
