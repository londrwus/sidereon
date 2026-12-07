# Platform v4 audit: current structure (design-only round)

Captured 2026-12-07 with Maya's demo portfolio ($127k, 5 accounts, 12 holdings), live backend.
Screenshots (full page): `docs/design/platform-v4/audit/<screen>-1440.png` and `<screen>-390.png`
for today, future, protect, autopilot, ask, explore, explore-detail, accounts, developers, verify, onboarding.
Raw sizes: `audit/measure-1440.json`, `audit/measure-390.json`.
(Mobile full-page shots show the fixed bottom tab bar mid-page; that is a capture artifact.)

## 1. Size of each screen

| Screen | Route | Height 1440 | Screens tall (900) | Height 390 | Top-level blocks | Cards incl. nested |
|---|---|---|---|---|---|---|
| Today | /app | 3868 | **4.3** | 3750 | **12** | **~30** |
| Future | /app/future | 2723 | 3.0 | 3947 | 8 | 8 |
| Protect | /app/protect | 1578 | 1.8 | 3310 | 9 | 12 |
| Autopilot sheet | /app/protect/autopilot | overlay | - | - | 1 modal, 4 parts | - |
| Ask | /app/ask | 985 | 1.1 | 1945 | 3 | 5 |
| Explore | /app/explore | 5166 | grid | 18332 | 4 + grid | 4 + 20/page |
| Explore detail | /app/explore/:id | 2442 | 2.7 | 4437 | 9 | 9 |
| Accounts | /app/accounts | 1048 | 1.2 | 2031 | 3 | 3 + 6 tiles |
| Developers | /app/developers | 1161 | 1.3 | 2415 | 4 | 4 |
| Verify | /app/verify | 900 | 1.0 | 844 | 1 (input only) | 1 |
| Onboarding | /app/connect | 1074 | 1.2 | - | 1 split page | ~14 tiles |

Ask and Explore (the two pages the user likes) have 3-4 blocks and one job each. Today has 12 blocks and ~6 jobs.

## 2. Header (Shell.tsx TopBar), measured at 1440

| Item | Value |
|---|---|
| Container | `max-w-[1440px]`, padding 16 / 24 / **32 px** (sm / lg) |
| Height | 60 px + ticker tape 36 px on Today/Future/Protect/Explore/Verify = **96 px chrome** |
| Logo | x 32-140 |
| Nav (5 tabs: Today Future Protect Ask Explore) | x 196-577 (tabs 73-82 px, `px-4`, gap 4) |
| Dead gap nav -> right cluster | **171 px** (x 577-748) |
| Right cluster | x 748-1408 = **660 px, 6 items**: search 320 px (xl), "2,088 live", bell, Connect wallet, avatar (+ data badge, hidden when live) |
| Content (`main`) | same `max-w-[1440px]`, 32 px padding -> **1376 px** wide at 1440; at 1920 it centres with 272 px margins |
| Hidden pages | Accounts, Developers only in the avatar menu; Verify only via receipts; no Portfolio page |

Read: logo and avatar sit 32 px from the screen edges; header and content run edge to edge. The right cluster
is wider than the nav (660 vs 381 px). Open question for the user: "less gap left and right" = pull the
header in (narrower container) or tighten the spread (shorter search, fewer right items). Both point to the same fix:
one shared, narrower container for header + content, and a slimmer right side (search icon + wallet + avatar).

## 3. Inventory per screen

E = essential for that page, S = secondary (could live inside a sheet / click-through), D = duplicated elsewhere.

### Today (/app), 12 blocks, 4.3 screens: the main problem

| # | Block | Shows | Visual | Data | Dup? | Verdict |
|---|---|---|---|---|---|---|
| 1 | Greeting header | "Good morning, Maya", date, synced; account logo stack; + Add account | logo stack | portfolio | stack also on Accounts | S |
| 2 | What changed (WhatChanged) | 1-line "bad case improved $662, mostly BTC" + 3 driver chips | chips w/ logos | /monitor/changes | bad case #1 | E (as a 1-liner) |
| 3 | Net worth + cone (NetWorth) | $127,258, 24h / month change, 5 horizon tabs, ForecastCone w/ event pins, **6 stat cells** (expected, good, bad, -10%, 20% dip, protected) | big serif number + cone | portfolio, history, useForecast | **= Future cone + stats**; bad case #2 | E (number + cone); stats S |
| 4 | Plan summary (PlanSummary) | "+$2,771 better bad case", 2 bars, cost / -10% / upside kept, 3 step rows, "See the 5 deals" | gold coins, bars | /plan | **same 3 steps as block 5**; bad case #3 | E (one of 4/5) |
| 5 | Your best deals (PlanRow, 3 DecisionCards) | Trim BTC, Trim NVDA, NO on US: amounts, before/after bad-case bars, Not now / Show me | coin logos, event photo, bars | /plan | **dup of 4**; bad case #4-6 | S (open from 4) |
| 6 | For you (ForYouCard) | good/bad case 90d; "Where it could grow" 4 upside cards w/ Boost; "Your bets" 4 stats + 3 rows; "Idle money" staking row | paintings/market photos, logos | /foryou | bad case #7; upside bets overlap Plan + Explore; bets = holdings | S (3 sub-pages in one card) |
| 7 | Coming up (ComingUp) | 5 dated event nodes: photo, odds, $ impact | market photos | risk events | pins on cone (3), Future | E (compact) |
| 8 | Autopilot card | 2 rules with toggles, last check | icons, toggles | /autopilot/rules | **= Protect Autopilot card = sheet** | S |
| 9 | Holdings table | tabs All/Stocks/Crypto/Cash/Predictions, 8 rows: price, 24h bar, value, weight, event that moves it | logos, day bars | portfolio | weight = Future Best mix; event col = Future exposure map | -> **Portfolio tab** |
| 10 | Allocation donut | 4 classes % | donut | portfolio | Best mix bars | -> Portfolio |
| 11 | Accounts list | 5 accounts, values | logos | portfolio | **= /accounts**, = block 1 stack | -> Portfolio |
| 12 | Moving now | 4 market cards (Yes/No) | market photos | /markets/explore?sort=movers | **= Explore grid / movers** | S (Explore owns it) |

Also: ticker tape (live odds) under the header. Today mobile order: cone, ForYou, WhatChanged, Plan, Coming up, Holdings, Movers (3750 px).

"Bad case" appears **7 times** on one Today page (cone stat, WhatChanged, Plan, 3 DecisionCards, ForYou header), plus Protect.

### Future (/app/future), 8 blocks

| # | Block | Visual | Data | Dup? | Verdict |
|---|---|---|---|---|---|
| 1 | Header "Your future": 20,000 futures, 30D/90D/1Y, Stamp receipt | astrolabe | - | receipt = Protect card | E (drop stamp button) |
| 2 | What if you're right? (BeliefComposer + 5 event chips) | event logos | /ask/belief, WASM | Ask "Price your hunch" | E (signature feature) |
| 3 | Cone "Your next 90 days" + 5 stats | cone, pins | useForecast / WASM | **= Today cone** | E |
| 4 | In that world (InThatWorld): biggest risk -$13,913, where it hits (5 bars), Pay $1,189 -> get $13,213, Protect CTA | flag image, bars, coins | risk events, hedge quote | Protect selected option | E |
| 5 | All 20,000 futures histogram | colored bars | sim | - | E (strong visual) |
| 6 | What drives the bad tail (4 bars) | thumbs, gold bars | sim cvar share | Coming up / In that world | S |
| 7 | Best mix for gain: share bars for 12 holdings + text box | bars | /plan best-mix | weights = Holdings, donut | -> Portfolio / S |
| 8 | Exposure map heatmap 7 x 6 | heat cells | risk events | Holdings "event" col, detail "what it means" | S (expert view) |

### Protect (/app/protect), 9 blocks

| # | Block | Visual | Dup? | Verdict |
|---|---|---|---|---|
| 1 | Header "Protection" + Cover Auto/25/50/100% | segmented | - | E |
| 2 | Overview: 49% gauge, 0% -> 49%, 2 bad-case bars, you pay / pays back / upside kept | gauge + bars | Today "Protected" stat, Plan | E (hero) |
| 3 | Protected on Solana (OnChainCoverage): connect wallet | Solana/Jupiter/Phoenix logos | wallet button in header | S |
| 4 | Protection options table (4 events) | event photos, Jupiter logo | Explore detail "Protect my portfolio" | E |
| 5 | Selected: Pay $1,189 -> get $13,213, 4 bars, Protect / Autopilot watches it | bars | **= Future In-that-world** | E |
| 6 | How it works 3 tiles (pay once / event decides / you get) | coins, flag, compass | Ask 3 tiles, landing | S (fold into 5) |
| 7 | Autopilot card (2 rules) | toggles | **= Today block 8 = sheet** | S |
| 8 | Notifications card | object icons | **= header bell** | S (bell only) |
| 9 | Risk receipts: stamp today's risk | gold compass | Future header button, Verify | S |

Autopilot sheet (overlay on Protect): telescope hero, rule type tabs (Odds up/down, Big move, Bad case, Check-up),
When (market + threshold slider), Then (Prepare cover / Notify me), Save; "Your rules" list. Good, self-contained. Keep as a sheet.

### Ask (/app/ask), fine per user
Price your hunch (painting bg, input, 5 chips) | 3 tiles (Say it / crowd's odds / back or protect; painting, telescope, coins) | Analyst chat (astrolabe, 4 suggested questions, input).
One job, 3 blocks, fits one screen at 1440.

### Explore (/app/explore), fine per user
Header + "Tradable on Solana" toggle | category chips with counts | Featured market (flag image, 13%, odds sparkline, Buy Yes/No, "if yes, your holdings" chips) + Biggest movers list | sort tabs (Trending, Movers, Ending soon, New, For your holdings) + venue filter | 4-col grid of market cards (photo, %, delta, Yes/No) | Load more.
Note: a large empty band (~2,300 px) before "Load more" in the 1440 shot (lazy grid space); mobile page is 18,332 px.

### Explore detail (/app/explore/:id), 9 blocks
Breadcrumb | hero (logo, tags, title, 28%) | How the odds moved (line chart, 1D-ALL) | Outcomes (2 bars) | What it means for you (7 holdings x if-YES/if-NO, **long repeated explanation text per row**) | What if the odds were different (slider + 4 stats) | How it resolves (rules paragraph) | right: Trade / Protect ticket, Hedge with a perp, Related markets.
Mostly fine; text-heavy rows in "What it means for you" and the rules paragraph break the visual-first rule.

### Accounts, Developers, Verify, Onboarding

| Screen | Blocks | Notes |
|---|---|---|
| Accounts | header + logo stack; Connected list (5 rows, value, % of total, Resync, delete); Add a connection (tabs Brokers/Wallets/Exchanges, 6 tiles, watch address, CSV, type in) | Add-connection grid = Onboarding grid; list = Today Accounts card. Fits Portfolio tab. |
| Developers | MCP URL + Copy; client tabs + command; Tools table (7); REST endpoints (18) | Pure text/code. Fine for its audience; not a main-nav page. |
| Verify | title + one input | Empty page; could be a dialog / sheet opened from a receipt. |
| Onboarding | painting left (3 stats); 3-step progress; "What do you trade" (3 personas); connector tabs + 6 tiles; watch address; CSV / type; 4 demo chips; CTA | Strong, keep. |

## 4. Duplicates (same data shown in several places)

| Thing | Where it appears |
|---|---|
| Forecast cone + stats | Today #3, Future #3 (same ForecastCone and stat labels) |
| Bad case number | Today x7, Future cone stats, In-that-world, Protect overview + selected, ForYou |
| Plan steps | Today Plan summary, Today Best deals, ForYou upside, Protect options |
| "Pay X -> get Y if it happens" | Future In-that-world, Protect Selected, Explore detail Protect tab, Plan deal cards |
| Autopilot rules | Today card, Protect card, Autopilot sheet, bell footer link |
| Notifications | header bell, Protect card, Today Autopilot footer |
| Accounts | Today greeting stack, Today Accounts card, /accounts, Onboarding grid |
| Holding weights | Today Holdings "weight", Allocation donut, Future Best mix bars |
| Event -> holding impact | Today Holdings "event" col, Future Exposure map, Explore detail "What it means for you", Drivers |
| Upcoming events | Today Coming up, cone pins (Today + Future), ticker tape |
| Market cards | Today Moving now, Explore grid, Explore movers, ticker |
| Risk receipt | Future header button, Protect card, Verify |
| "How it works" 3 tiles | Protect, Ask (+ landing) |

## 5. What overwhelms

1. **Today does everything**: summary, plan, plan again, ideas, bets, staking, calendar, rules, holdings, allocation, accounts, markets. 12 blocks, 4.3 screens, ~30 cards.
2. **Same number, many frames**: bad case x7 on Today; cone on two pages; "pay -> get" on four.
3. **Portfolio has no home**: holdings, allocation, accounts, weights (Best mix), bets and idle money are spread over Today, Future, Accounts and ForYou. This is the "Portfolio" tab the user asks for.
4. **Expert blocks inline**: Exposure map, bad-tail drivers, Best mix text box, 6-stat rows sit on main pages instead of behind a click.
5. **Side panels repeat** on Protect (Autopilot, Notifications, Receipts) what the header bell and the sheet already do.
6. **Header**: 6 right-side items, 320 px search, 171 px dead gap, + ticker = 96 px chrome; three pages hidden in the avatar menu.
7. **Text leaks**: Explore detail per-holding explanations, Best mix paragraph, Developers (fine), resolution rules.

## 6. Building blocks worth keeping (strong visuals)

| Block | Why |
|---|---|
| Big serif net worth + ForecastCone with event pins | the product in one picture |
| Coming Up nodes (photo + odds + $ impact) | visual calendar, no reading |
| Protection gauge (49%) + before/after bad-case bars | instantly readable "how covered am I" |
| Pay -> get bars (Selected / In that world) | protection explained by two bars |
| 20,000 futures histogram | proof of the quant engine, the WASM "19 ms" chip |
| Belief composer + event chips | the "what if you're right" feature |
| Decision card (logo -> logo, before/after bars) | one clear action per card |
| Holdings rows (logo, day bar, weight, event thumb) + allocation donut | core of a Portfolio tab |
| Where it hits bars (In that world) | holding-level impact without a table |
| Market cards with photos, Explore featured hero | users like Explore as is |
| Autopilot sheet (telescope hero, When / Then) | already a good "opens inside" pattern |
| Gold objects + paintings (astrolabe, coins, telescope, compass) | brand, keep as one hero per page |

## 7. Pointers for the v4 structure (input for the design step)

- 6 tabs: **Today, Portfolio, Future, Protect, Ask, Explore**. Accounts folds into Portfolio; Developers + Verify stay off the main nav.
- Today = 4 blocks max, one screen: net worth + cone, what changed (1 line), the plan (1 card, deals open in a sheet), coming up.
- Portfolio = holdings table + donut + accounts + bets + idle money + best mix (weights now vs better).
- Future = what-if composer, cone, in-that-world, histogram; drivers / exposure map behind "See why".
- Protect = gauge hero, options list, selected pay -> get; how-it-works, autopilot, receipts as sheets or one-liners.
- Show each number once per page; other places link to it.
