# Platform v4 IA: Portfolio-centric (proposal, design only)

Angle: **Portfolio is the hub.** Every holding is one row; one click opens everything about it (what could move it, its
protection, a what-if). Today shrinks to a one-screen brief. Future and Protect each do one job. Ask and Explore stay as they are.

Rules this follows: max 4 primary blocks per tab, each block leads with a visual, captions <= 8 words, each number once
per page (other places link to it), expert detail behind a click.

## 1. Tab bar

| # | Tab | Route | Icon (phosphor) | The one question |
|---|---|---|---|---|
| 1 | Today | /app | `SunHorizon` | What should I know right now? |
| 2 | **Portfolio** (new) | /app/portfolio | `ChartPieSlice` | What do I own, and what moves it? |
| 3 | Future | /app/future | `Planet` | What could happen, and what if I'm right? |
| 4 | Protect | /app/protect | `ShieldCheck` | How covered am I, at what price? |
| 5 | Ask | /app/ask | `ChatCircleDots` | (unchanged) |
| 6 | Explore | /app/explore | `Compass` | (unchanged) |

Desktop: text tabs, no icons, active tab = bronze underline. Mobile: icons + labels (section 9).

## 2. Header (1440)

| Item | Now | Proposed |
|---|---|---|
| Container | 1440 max, 32 px padding, header and content run edge to edge | **One shared container for header and content: 1280 max, 32 px padding** (logo and avatar land at x 112 / 1328 at 1440) |
| Height | 60 + 36 ticker = 96 px | **56 px**; ticker only on Explore + Explore detail |
| Left | logo, 171 px dead gap after the nav | logo, 40 px gap, 6 tabs right after it |
| Right | 6 items, 660 px (320 px search, "2,088 live", bell, wallet, avatar) | **4 items, ~270 px**: search icon (opens the existing ⌘K palette), bell, wallet pill (Solana logo + "Connect" or `7xKX…3f`), avatar |
| "2,088 live" | header | Explore page header |
| Bell | notifications + Autopilot link | **the only notifications home**: alerts, Autopilot fires, "Alerts to chat" row, Solflare alerts row |
| Avatar menu | Accounts, Developers | Accounts (-> Portfolio accounts sheet), Developers & MCP, Verify a receipt, Alerts settings, Demo / sign out |

Open question for the user: "less gap" read here as "narrower, tighter header". Fallback if he meant the opposite: keep
1440 / 32 px but the same 4-item right side (removes the 171 px gap and halves the right cluster).

## 3. Today: short brief (one screen at 1440, ~1.3 at 390)

Small line above: "Good morning, Maya · synced 2 min ago" (no logo stack; it moves to Portfolio).

| # | Block | Lead visual | Caption (<= 8 words) | On click |
|---|---|---|---|---|
| 1 | Net worth + cone | big serif $127,258, 24h delta, 90-day cone with 3 event pins; end labels good / bad | "Your money, the next 90 days" | cone -> Future; pin -> Event sheet |
| 2 | What changed | one strip: 3 logo chips + one delta | "Bad case $662 better, mostly BTC" | Changes sheet |
| 3 | Your plan | gold coins + 2 bars (bad case now vs after) + logo row of the moves | "3 moves, bad case $2,771 better" | Plan sheet |
| 4 | Coming up | row of 5 event nodes (photo, odds, $ impact) | "Events that move your money" | Event sheet |

Sheets opened from Today:
- **Changes sheet**: driver list, each with logo + before/after bar + time; link "See holding" -> Holding sheet.
- **Plan sheet**: the 3-5 Decision cards (logo -> logo, before/after bars, Not now / Do it). Do it -> existing HedgeTicket.
  Also holds "Where it could grow" upside ideas (from For you) as a second tab "Grow".
- **Event sheet**: photo, odds sparkline, "Where it hits" bars for your holdings, buttons Protect (-> Protect, option
  pre-selected), Price your hunch (-> Future composer prefilled), Open market (-> Explore detail).

## 4. Portfolio: the hub (new)

Header strip: total value (serif) + account logo stack + "+ Add account" (opens the existing ConnectDialog grid).

| # | Block | Lead visual | Caption | On click |
|---|---|---|---|---|
| 1 | Mix | donut with toggle **Money / Risk** (Risk = share of the bad case per class); ghost ring = better mix | "Where your money and risk sit" | slice -> filters table; "Better mix" -> Best mix sheet |
| 2 | Holdings | table: logo + name, value, weight bar, 24h bar, risk meter (5 dots), "moved by" event photo, shield fill = protected % ; tabs All / Stocks / Crypto / Cash / Bets; sorted by risk | "12 holdings, riskiest first" | row -> **Holding sheet** |
| 3 | Bets and cover | cards: market photo, side, P&L bar, tag "protects NVDA" when it is a hedge (Polymarket, Jupiter, Phoenix perps) | "Bets and protection you hold" | card -> Explore detail; perp -> Phoenix positions |
| 4 | Accounts | rows: logo, value, % bar, synced dot; last row "Idle cash $8,400 · could earn 7%" | "Where it's held" | account -> Account sheet; idle row -> Idle money sheet |

**Holding sheet** (right drawer 480 px; bottom sheet on mobile; deep link /app/portfolio/:symbol), top to bottom:
1. Logo, name, value, weight, 30-day sparkline.
2. **What could move it**: 3 event cards (photo, odds, "$-4,100 if yes").
3. **In a bad case**: bar now vs protected; "4% of your bad case".
4. **Its protection**: current cover (shield %) or best option as Pay -> get bars + Protect (HedgeTicket).
5. **What if**: mini belief box prefilled ("BTC falls 20%"), instant WASM bar, "Open in Future".
6. Footer: held in (account logos), plan move if any ("Trim $3,200"), Trade on Explore.

Other Portfolio sheets:
- **Best mix sheet**: per holding, now vs better weight bars; one number "+$X expected"; "Make these moves" -> Plan sheet.
- **Account sheet**: holdings in that account, resync, remove, Phoenix positions (perp wallets).
- **Idle money sheet**: staking row(s), APY bar, Do it.

`/app/accounts` redirects to `/app/portfolio?sheet=accounts` (connected list + add-connection grid, CSV, watch address).

## 5. Future: one job, the simulation

Header: "20,000 futures in 8 ms" chip + 30D / 90D / 1Y. (Stamp receipt button removed; receipts live in Protect.)

| # | Block | Lead visual | Caption | On click |
|---|---|---|---|---|
| 1 | What if you're right? | belief composer over astrolabe + 5 event chips | "Say a hunch, see your money" | result -> In that world updates |
| 2 | Your next 90 days | cone with pins; 3 end labels (good, expected, bad) | "Most likely range for your money" | "More numbers" -> popover (-10% odds, 20% dip, protected) |
| 3 | In that world | "Where it hits" bars by holding + one CTA "Cover this from $1,189" | "Who wins, who loses" | bar -> Holding sheet; CTA -> Protect, option pre-selected |
| 4 | All 20,000 futures | histogram, bad tail in bronze | "Every future we ran" | "See why" -> **Drivers sheet** |

**Drivers sheet** (2 tabs): Bad-tail drivers (4 bars with thumbs) | Exposure map (7 x 6 heat cells). Expert view, never inline.
Best mix leaves Future (-> Portfolio).

## 6. Protect: one job, cover

Header: Cover segmented Auto / 25 / 50 / 100%.

| # | Block | Lead visual | Caption | On click |
|---|---|---|---|---|
| 1 | Coverage | gauge 49% + bad-case bars before / after; 3 numbers: you pay, pays back, upside kept | "Half your bad case is covered" | gauge -> Holding list by shield % |
| 2 | Options | 4 rows: event photo, cost, pays, venue logo (Jupiter / Phoenix); top row tagged "best cover for the price" | "Best cover for the price first" | row -> selects it in 3 |
| 3 | Selected | Pay -> get bars, Protect button, toggle "Autopilot watches it" | "Pays when it hurts" | Protect -> HedgeTicket (Phoenix setup, Share inside); "?" -> How-it-works popover (3 tiles) |
| 4 | Status strip | one row, 3 icon cells | "Autopilot · On Solana · Receipt" | cells -> sheets below |

Status strip sheets:
- **Autopilot sheet**: the existing one (telescope hero, When / Then, your rules). Route /app/protect/autopilot unchanged.
- **On Solana sheet**: on-chain coverage (Jupiter outcome positions, Phoenix perps), connect wallet.
- **Receipt sheet**: stamp today's risk (AttestDialog), past receipts, "Verify a receipt" (Verify dialog).

Notifications card removed (bell owns it).

## 7. Ask and Explore: unchanged

- Ask: as is. Its 3 how-it-works tiles stay (the user likes the page).
- Explore: as is; owns the ticker, the "2,088 live" count and the old Today "Moving now" (movers sort + featured hero).
- Explore detail (optional, small): "What it means for you" becomes "Where it hits" bars (text on hover / tap);
  "How it resolves" collapses to a disclosure. Ask the user before touching it.

## 8. Where every current card goes (nothing lost, no duplicates)

| Current card | New home |
|---|---|
| Today 1 greeting + logo stack + Add account | greeting line stays on Today; logo stack + Add -> Portfolio header |
| Today 2 What changed | Today block 2 (one line) + Changes sheet |
| Today 3 net worth + cone | Today block 1 (cone with 2 end labels only) |
| Today 3 six stat cells | Future block 2 end labels + "More numbers" popover |
| Today 4 Plan summary | Today block 3 |
| Today 5 Best deals (3 Decision cards) | Plan sheet |
| Today 6 For you: Where it could grow | Plan sheet, "Grow" tab |
| Today 6 For you: Your bets | Portfolio block 3 |
| Today 6 For you: Idle money | Portfolio block 4 last row + Idle money sheet |
| Today 6 For you: good/bad 90d header | dropped (= cone) |
| Today 7 Coming up | Today block 4 + Event sheet |
| Today 8 Autopilot card | Protect status strip -> Autopilot sheet; fires in the bell |
| Today 9 Holdings table | Portfolio block 2 (+ risk, shield columns) |
| Today 10 Allocation donut | Portfolio block 1 |
| Today 11 Accounts list | Portfolio block 4 |
| Today 12 Moving now | Explore (movers sort / featured) |
| Ticker tape | Explore + Explore detail only |
| Future 1 header + Stamp receipt | Future header; stamp -> Protect Receipt sheet |
| Future 2 Belief composer | Future block 1 (mini copy in Holding sheet opens it) |
| Future 3 cone + stats | Future block 2 |
| Future 4 In that world | Future block 3 (pay -> get bars -> one CTA; bars live in Protect) |
| Future 5 histogram | Future block 4 |
| Future 6 bad-tail drivers | Drivers sheet |
| Future 7 Best mix | Portfolio Best mix sheet |
| Future 8 Exposure map | Drivers sheet tab 2 (per-holding row also in Holding sheet "What could move it") |
| Protect 1 header + cover segmented | Protect header |
| Protect 2 overview gauge | Protect block 1 |
| Protect 3 Protected on Solana | On Solana sheet |
| Protect 4 options table | Protect block 2 |
| Protect 5 Selected pay -> get | Protect block 3 |
| Protect 6 How it works tiles | "?" popover in block 3 |
| Protect 7 Autopilot card | Status strip -> Autopilot sheet |
| Protect 8 Notifications card | bell |
| Protect 9 Risk receipts | Status strip -> Receipt sheet |
| Autopilot sheet | unchanged |
| Chat alerts / Solflare alerts rows | bell + avatar "Alerts settings" |
| Ask (3 blocks) | unchanged |
| Explore (grid, featured, filters) | unchanged |
| Explore detail (9 blocks) | unchanged (optional bars change) |
| Accounts page | Portfolio accounts sheet (route redirects) |
| Developers page | avatar menu "Developers & MCP" + footer link; page unchanged |
| Verify page | Verify dialog (from Receipt sheet / avatar); /app/verify opens it over Protect |
| Onboarding | unchanged, first-run route |
| Command palette, HedgeTicket, AttestDialog | unchanged global overlays |

Number-once check: bad case = Today cone label, Portfolio risk view, Future cone label, Protect bars: once per page.
Pay -> get bars = Protect block 3 and inside sheets only. Weights = Portfolio only. Market cards = Explore only.

## 9. Mobile (390)

- Top bar 52 px: logo, Explore (`Compass`), search, bell, avatar. Wallet pill moves into the avatar menu and the HedgeTicket.
- Bottom bar, 5 tabs: **Today · Portfolio · Future · Protect · Ask**. Explore sits in the top bar (markets are secondary);
  also reached from Event sheets and Ask.
- All sheets = full-height bottom sheets with a drag handle; drawers become sheets.

| Tab | 390 order |
|---|---|
| Today | net worth + cone, what-changed strip, plan card, coming-up swipe row (~1.3 screens) |
| Portfolio | total + logo stack, Money/Risk stacked bar (donut too small), holdings list (logo, name, value, weight bar, risk dots, shield), bets swipe row, accounts list |
| Future | belief box, cone, where-it-hits bars, histogram |
| Protect | gauge + bars, selected pay -> get, options list, status strip (3 icon rows) |
| Ask / Explore | as now |

Holding list on mobile drops the 24h and "moved by" columns; both are in the Holding sheet.

## 10. First-time and empty states

| State | Behaviour |
|---|---|
| No accounts, first visit | /app -> Onboarding (unchanged: painting, 3 personas, connector grid, watch address, 4 demo chips) |
| No accounts, skipped | tabs visible. Today: painting hero + "Connect your first account" + "Try a demo portfolio". Portfolio: grey ghost donut + 14 connector logos + watch-address field. Future: composer works on a sample, labelled "Sample portfolio". Protect: gauge at 0% in grey + "Connect to see your cover". Ask, Explore: fully work. |
| Demo loaded | thin top line "Demo portfolio · Connect yours" (one line, no badge) |
| Only wallets / no bets | Bets block hidden, never an empty card |
| No protection yet | shield column empty; Protect block 1 shows 0% and the best option |
| Account sync error | amber dot on the row + Resync in the Account sheet |
| No wallet when protecting | existing NoWalletDialog |

## 11. Reachability check (every feature)

| Feature | Path |
|---|---|
| Plan / deals | Today block 3 -> Plan sheet |
| Protection | Protect tab; per holding: Holding sheet |
| Autopilot | Protect status strip; "Autopilot watches it" toggle; bell fires |
| Best mix / rebalance | Portfolio donut "Better mix" -> Best mix sheet -> Plan sheet |
| What changed | Today block 2 |
| What if you're right | Future block 1; Holding sheet mini box; Event sheet "Price your hunch"; Ask |
| On-chain coverage | Protect status strip -> On Solana sheet; Portfolio Bets block |
| Receipts / Verify | Protect status strip -> Receipt sheet -> Verify dialog; avatar menu |
| Developers / MCP | avatar menu; footer |
| Accounts / connect | Portfolio header "+ Add", Accounts block, avatar menu |
| Notifications / chat alerts | bell |
| Markets | Explore; Event sheet; Bets cards |
