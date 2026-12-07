# Platform v4 IA: question-centric (proposal, design only)

One tab = one plain question = one hero visual. Max **3 blocks** per page. Everything else is a
**row** (click to expand in place) or a **sheet** (right drawer 520 px on desktop, full-height bottom sheet on phone).
Each number appears **once per page**; other places link to its owner.

## 1. Tab bar

| # | Tab | Question it answers | Icon (Phosphor, regular / fill when active) | Hero visual |
|---|---|---|---|---|
| 1 | Today | Am I OK? | `SunHorizon` | Big serif net worth + 30-day mini cone |
| 2 | Portfolio (new) | What do I own? | `ChartPieSlice` | Allocation donut + total + account logos |
| 3 | Future | What could happen? | `Hourglass` | Big forecast cone with event pins |
| 4 | Protect | How do I stay safe? | `ShieldCheck` | Coverage gauge + before/after bars |
| 5 | Ask | (unchanged) | `ChatCircleText` | Belief box on painting |
| 6 | Explore | (unchanged) | `Compass` | Featured market + photo grid |

Order = the user's day: check, own, look ahead, protect, then the tools (Ask, Explore).
Accounts, Developers, Verify leave the nav (see header).

## 2. Header

| | Now | Proposal |
|---|---|---|
| Container | 1440 max, 32 px padding (1376 wide) | **one shared container for header + content: max 1280, 40 px padding = 1200 content**; 120 px outer margin at 1440 |
| Height | 60 + 36 ticker = 96 px | **64 px**, ticker only on Explore |
| Left | logo, 5 tabs, then 171 px dead gap | logo, 40 px, **6 tabs** (~88 px each) |
| Right | 660 px, 6 items (320 px search, "2,088 live", bell, wallet, avatar) | **~220 px, 4 items**: search icon (opens ⌘K: holdings, markets, pages, actions), bell, wallet chip (Solana logo + `7xKX…9f`, or "Connect wallet"), avatar |
| "2,088 live" | header | Explore header |
| Bell | notifications | Sheet with 2 tabs: **Alerts** / **Autopilot log**; footer "Manage rules" opens Autopilot sheet. Only place notifications live. |
| Avatar menu | Accounts, Developers | **Accounts** (opens Portfolio > Accounts sheet), **Developers & MCP**, **Verify a receipt** (Receipt sheet), Data & settings, Sign out |

```
| 120 |  [Sidereon]  Today  Portfolio  Future  Protect  Ask  Explore      [⌕] [🔔] [◎ 7xKX…9f] (M) | 120 |
        <-------------------------------- 1200 content ----------------------------------->
```
If "less gap" only meant tightening the spread: keep 1376 but drop the dead gap and the 660 px right side; the
1200 container is the recommended read (header and content line up, calmer on wide screens).

## 3. Per tab

Sheets are shared components, one home each (section 4). "Row" = a single line with icon, number, chevron.

### Today: "Am I OK?" (12 blocks / 4.3 screens -> 3 blocks / ~1 screen)

| # | Block | Lead visual | Caption (<= 8 words) | Click opens |
|---|---|---|---|---|
| 1 | **Status hero** | $127,258 big serif, 24h delta, 30D mini cone with 3 pins; one line under: bad case 90d + protected % | "Your money, and the next 30 days" | Cone -> Future. Delta chip "Bad case +$662 · BTC" -> **What-changed sheet** (3 driver bars with logos) |
| 2 | **One thing to do** | One Decision Card: logo -> logo, before/after bars, Show me / Not now | "Best next step: +$1,140 safer" | "+4 more steps" -> **Plan sheet** |
| 3 | **Coming up** | 4-5 event nodes: photo, odds, $ impact | "What moves your money this month" | Node -> **Event sheet** |
| row | Autopilot | telescope icon, "2 rules on · checked 08:12" | | **Autopilot sheet** |

Empty plan state: compass object, "Nothing to do today". Greeting shrinks to one small line above the hero.

### Portfolio: "What do I own?" (new home for 4 scattered places)

| # | Block | Lead visual | Caption | Click opens |
|---|---|---|---|---|
| 1 | **Hero** | Donut (stocks / crypto / cash / bets) + $127,258 + account logo stack + "+ Add" | "Everything you own, 5 accounts" | Donut slice filters block 2. Logo stack -> **Accounts sheet** |
| 2 | **Holdings** | Tabs All / Stocks / Crypto / Cash / Bets; rows: logo, day bar, value, weight bar, thumb of the event that moves it | "12 holdings, biggest first" | Row -> **Holding drawer**. Bets tab starts with 4-number strip (in play, could win, P/L, open). Cash row shows "Idle $8,400 earning 0%" -> **Idle-money sheet** |
| 3 | **Better mix** | Two stacked bars: Now vs Better mix | "Same upside, bad case +$1,900" | "See all 12" expands share bars in place; "Steps" -> **Plan sheet** filtered to Mix |
| row | Accounts | logos, "5 accounts · synced 2 min ago" | | **Accounts sheet** |

### Future: "What could happen?"

| # | Block | Lead visual | Caption | Click opens |
|---|---|---|---|---|
| 1 | **Cone hero** | Big cone, 30D / 90D / 1Y, event pins; 3 numbers only: good / likely / bad; chip "20,000 futures · 8 ms" | "Your next 90 days, 20,000 ways" | Pin -> **Event sheet** |
| 2 | **What if you're right?** | Belief box + 5 event chips; answer redraws the cone as "your world" and shows **In that world**: biggest hit, where-it-hits bars (5), pay -> get bars | "Say what you expect. See your money." | "Protect against it" -> Protect with that option selected |
| 3 | **All 20,000 futures** | Histogram, bad tail in red | "Every future we ran, one bar each" | Row "Why the bad tail?" expands driver bars (4). Row "Stress tests" expands market -10% / crypto -20%. Row "Every event × holding" -> **Exposure drawer** (heatmap) |

Moves out: Best mix -> Portfolio; Protected stat -> Protect; Stamp receipt button -> Protect row.

### Protect: "How do I stay safe?"

| # | Block | Lead visual | Caption | Click opens |
|---|---|---|---|---|
| 1 | **Coverage hero** | Gauge 49%, before/after bad-case bars, cover Auto / 25 / 50 / 100%; 3 numbers: you pay, pays back, upside kept | "Pays when it hurts. Costs less." | "?" -> How-it-works popover (3 tiles: pay once / event decides / you get paid) |
| 2 | **Protection options** | 4 rows: event photo, odds, cost, pays-back bar, venue logo (Jupiter / Phoenix) | "Best cover for the price, first" | Row expands in place: pay -> get bars + "Protect" button (one selected option, no separate card) |
| 3 | **Live on Solana** | Wallet + Solana / Jupiter / Phoenix logos; held positions with value now | "Your protection, on-chain" | No wallet: "Connect wallet" (same as header chip). Position -> **Event sheet** |
| row | Autopilot | "2 rules on" | | **Autopilot sheet** |
| row | Risk receipts | gold compass, "Last stamped 3 Dec" | | **Receipt sheet** (stamp today + verify input + list) |

Notifications card removed (bell owns it).

### Ask: unchanged (Price your hunch, 3 tiles, analyst chat)
Only link change: a hunch answer gets "See it in your money" -> Future block 2 prefilled.

### Explore: unchanged (featured, movers, chips, grid)
Gains the "2,088 live" count and the ticker tape. **Explore detail**: "What it means for you" text rows become
if-YES / if-NO bars per holding (no sentences); resolution rules -> collapsed row "How it resolves"; Protect tab in the
ticket opens the same pay -> get component as Protect.

## 4. Shared sheets (each built once)

| Sheet | Contains | Opened from |
|---|---|---|
| Plan | Summary bar "+$2,771 safer bad case", cost, upside kept; tabs **Safer** (trims, protection) / **Grow** (ForYou upside ideas with Boost) / **Mix** (rebalance steps); Decision Cards; "Let Autopilot do it" | Today 2, Portfolio 3 |
| Event | Photo, odds line, where-it-hits bars, pay -> get, Protect / Trade, "Open market" | Today 3, Future pins, Protect 3 |
| What changed | Bad-case delta, 3 driver bars with logos, since-when toggle | Today 1 chip |
| Holding drawer | Price chart, weight now vs better, events that move it (bars), Trim / Protect / Trade | Portfolio 2 |
| Idle money | Staking / yield options with logos, rate bars | Portfolio cash row |
| Accounts | Connected list (value, %, resync, remove) + Add (Brokers / Wallets / Exchanges tiles, watch address, CSV, type in) | Portfolio, avatar, `/app/accounts` deep link |
| Autopilot | Existing sheet: telescope, When / Then, Your rules | Today row, Protect row, bell footer |
| Receipt | Stamp today on Solana, past receipts, **Verify** input + result | Protect row, avatar, `/app/verify?id=` deep link |
| Exposure drawer | Event × holding heatmap (full width) | Future 3 |

## 5. Where every audit card goes (nothing lost, no duplicates)

| Audit card | New home |
|---|---|
| Today 1 greeting + logo stack + Add | small greeting on Today; logos + Add -> Portfolio hero |
| Today 2 What changed | Today hero chip -> What-changed sheet |
| Today 3 net worth + cone + 6 stats | net worth + mini cone + 2 numbers on Today; full cone + 3 stats on Future; -10% / dip -> Future Stress row; protected -> Protect |
| Today 4 Plan summary | Plan sheet header |
| Today 5 Best deals (3 cards) | top 1 on Today block 2; all in Plan sheet |
| Today 6 For you: growth ideas | Plan sheet > Grow |
| Today 6 For you: your bets | Portfolio > Bets tab |
| Today 6 For you: idle money | Portfolio cash row -> Idle-money sheet |
| Today 7 Coming up | Today block 3 |
| Today 8 / Protect 7 Autopilot card | one row on Today + Protect -> Autopilot sheet |
| Today 9 Holdings | Portfolio block 2 |
| Today 10 Donut | Portfolio hero |
| Today 11 Accounts list / Accounts page | Accounts sheet |
| Today 12 Moving now | Explore movers (already there) |
| Ticker | Explore only |
| Future 1 header + Stamp receipt | Future hero chip; stamp -> Receipt sheet |
| Future 2 What if + Future 4 In that world | merged: Future block 2 |
| Future 3 cone | Future hero |
| Future 5 histogram | Future block 3 |
| Future 6 bad-tail drivers | Future row "Why the bad tail?" |
| Future 7 Best mix | Portfolio block 3 (+ Plan > Mix) |
| Future 8 Exposure map | Exposure drawer |
| Protect 1 + 2 cover + gauge | Protect hero |
| Protect 3 On-chain coverage | Protect block 3 |
| Protect 4 options + 5 selected | Protect block 2 (row expands) |
| Protect 6 How it works | "?" popover on Protect hero |
| Protect 8 Notifications | bell |
| Protect 9 Risk receipts / Verify page | Receipt sheet |
| Ask, Explore | unchanged |
| Explore detail | same page; text rows -> bars; rules -> row |
| Developers | avatar > Developers & MCP (page kept) |
| Onboarding | kept as first-run page (`/app/connect`) |

## 6. Mobile (390)

- **Top bar** 56 px: logo, search icon, bell, avatar. Wallet chip moves into the avatar sheet.
- **Bottom bar** (6 tabs, 65 px each, icon + 10 px label): Today, Portfolio, Future, Protect, Ask, Explore.
  Fallback if too tight in testing: 5 tabs + Ask as a top-bar icon.
- Each page: hero first and fully visible above the fold; blocks stack; rows stay collapsed.
- Target heights: Today ~1.4 screens (was 4.4), Portfolio ~2 (holdings list scrolls), Future ~2.5 (was 4.7), Protect ~2 (was 3.9).
- Coming up and Protect options become horizontal swipe cards; donut 200 px with legend below.
- All sheets = full-height bottom sheets with grab handle; Holding drawer = pushed page with back arrow.

## 7. First-time / no-accounts

| Where | State |
|---|---|
| First visit | Onboarding (`/app/connect`, kept): painting, 3 steps, connector tiles, watch address, CSV, **Try demo portfolio** |
| Today, no accounts | Hero = "Connect your first account" + 6 logo tiles + "14 more" + "Try demo"; Coming up shows general events (odds, no $ impact) so it is never empty |
| Portfolio | Outline donut ring + "Add an account" (opens Accounts sheet) |
| Future | Cone on an example $10k mix, labelled "Example"; belief box works |
| Protect | Gauge at 0%, "Add holdings to see your bad case" |
| Watch-only (address, no wallet) | Everything shows; Protect buttons ask for "Connect wallet" |
| Ask, Explore | Fully usable without accounts |

## 8. Feature reachability check

| Feature | Path |
|---|---|
| Plan | Today block 2 -> Plan sheet; Portfolio 3 |
| Protection | Protect tab; Future block 2; Event sheet; Explore detail |
| Autopilot | Today row, Protect row, bell footer |
| Best mix / rebalance | Portfolio block 3 -> Plan > Mix |
| What changed | Today hero chip |
| On-chain coverage | Protect block 3 |
| Receipts / verify | Protect row, avatar, deep link |
| Developers / MCP | avatar menu |
| Accounts / connect | Portfolio hero + row, avatar, header wallet chip |
| Notifications | bell |

## 9. Before / after

| Page | Blocks now | Blocks v4 | Screens @1440 now -> target |
|---|---|---|---|
| Today | 12 | 3 + 1 row | 4.3 -> ~1 |
| Portfolio | (none) | 3 + 1 row | new, ~1.6 |
| Future | 8 | 3 + 3 rows | 3.0 -> ~2 |
| Protect | 9 | 3 + 2 rows | 1.8 -> ~1.3 |
| Header chrome | 96 px, 6 right items | 64 px, 4 right items | |
