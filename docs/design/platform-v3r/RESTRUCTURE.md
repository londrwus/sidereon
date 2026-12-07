# App v3r: restructure of App v3 (design only)

Direction (user): keep the App v3 look; take the v4 header and components; put fewer blocks on each page; fold secondary
cards into a parent and open them as a centred detail modal on click (the v3 hedge-ticket pattern, never a side drawer);
no process-stage pitching. Ask and Explore keep their pages and only get the new header.

Pen frames built (sidereon.pen, area x 0..7800, y 62000..70000):
- `I8U2L` App v3r / Today (1440 x 1586). Copy of v3 Today XuXcl, restructured.
- `HQntw` App v3r / Today · Move open (1440 x 900). Today, dimmed and blurred, with the detail modal centred.
- `TcIxx` App v3r / Components (1600 wide). The v4 pieces in use, plus the adapted v3 pieces.
- PNG: one per App v3r frame in this folder. Canonical numbers for every frame: `DEMO_NUMBERS.md`.
- `HQntw` shows the Bitcoin hedge (Phoenix perp) Move modal; the event-cover version is the `TlF0y` default.

## 0. Rules for every page

- Header: v4 `lxcHa` instance, 1440 x 56, full bleed, 24 px sides. Tabs: Today · Portfolio · Future · Protect · Ask · Explore.
  Right side: search, bell with dot, wallet chip, avatar. The v3 ticker tape appears on Explore only.
- Body: 24 px sides (content 1392 wide), 28 px top, 28 px between blocks, 48 px bottom. Blocks use the v3 card style:
  fill #161514, 1 px #2A2724, radius 12, padding 24. Titles are Halant 22-38, labels Geist Mono 10-11, body Inter 13-14.
- At most 4 primary blocks on a page. Anything secondary lives inside a parent block and opens as a detail modal.
- Every detail opens as a centred modal (spec in section 7). On mobile the same content goes into the 390 bottom sheet.
- One accent (bronze) button per view. Other buttons are secondary (#2A2826) or plain "Not now" text.
- No "Step 1/2/3", no "how it works" strips, no journey labels, no explainer banners.
- No card appears on two pages. A modal can open from several places, because a modal is not a page card.

## 1. Today (built: `I8U2L`)

Primary blocks, in order:
1. **Greeting row**: "Good evening, Maya" plus the date/sync line on the left. On the right, the v4 Verdict
   (amber "Mostly OK · 2 risks before Jan 1"; the same state shows on Ask's status line and as the bell dot). The
   greeting line is one plain sentence: "You're mostly OK. Two risks land before Jan 1, and your plan makes both smaller."
   No loss numbers in it.
2. **Net worth hero**, full width: eyebrow, range toggle, $124,977.20 with today/month deltas, the v3 forecast cone
   (stretched to 1344 px, event pins at Dec 31 and Jan 28). Bottom strip: "Likely in 90 days $126,714 ▲1.4%" on the left,
   and four status chips on the right.
3. **Your plan**: the "Checked 19:00 · Autopilot watching" chip, then three cards in one row: Plan Summary (coins, "$4,445
   smaller bad case" in gold, never green, now/with-plan bars, cost / −10% chance / upside kept, accent "Review the plan")
   and the plan's two moves as v3 decision cards (AI-stock crash cover; Bitcoin hedge with a Phoenix perp, showing
   "Margin · comes back $2,130 → pays ~$117 per $1k BTC falls") with a secondary "Review" button. All numbers:
   `DEMO_NUMBERS.md`.
4. **Coming up for your money**, full width: a timeline with 5 painting tiles (% and $ chips) and "All events →".

Card-by-card map of v3 Today (XuXcl):

| v3 block | v3r |
|---|---|
| Top bar (v3) | Replaced by the v4 header `lxcHa` with Today active |
| Ticker tape | Moves to Explore only |
| Greeting + date line | Stays (block 1, left) |
| Accounts logo stack "4 accounts · all synced" | Moves to Portfolio (Accounts block) and Avatar menu > Accounts |
| "+ Add account" button | Moves to Portfolio (Accounts block) |
| (new) Verdict | Block 1, right |
| Net worth value + deltas + range toggle | Stays (block 2) |
| Forecast cone with event pins | Stays (block 2), full width. A pin opens the **Event modal** |
| Stat "Likely in 90 days" | Stays (block 2 strip, left) |
| Stat "Bad case · 1 in 20 −$20,564" | Becomes chip "Bad 90 days −$20.6k [1 IN 20]". Opens the **Simulations modal** |
| Stat "Chance of −10% 15% · 1 in 7" | Folds into the **Simulations modal** (facts table) |
| Stat "Protected 0% · Protect →" | Becomes chip "Not covered yet · plan ready". Goes to the Protect page |
| (new) chip "Autopilot · watching 3 rules" | Opens the **Autopilot modal** |
| (new) chip "20,000 simulations" | Opens the **Simulations modal** |
| Right column "Sidereon's plan · 3 steps" | Becomes the first card of Your plan, retitled "2 moves". Its item list is removed (the two cards are the list). The CTA "Review the plan" opens the **Plan modal** |
| Plan card "Cover a 2027 recession" | Stays (block 3). Card or "Review" opens the **Move modal** |
| Plan card "Cover an AI-stock crash" | Stays (block 3). Opens the **Move modal** |
| Plan card "Trim Nvidia into USDC" | Removed. The Move modal keeps "Sell some" as a third choice |
| Link "You sign every trade →" | Removed. It becomes the fine print line in every modal |
| Coming up timeline (5 tiles) | Stays (block 4), full width. A tile opens the **Event modal**. "All events →" opens Explore filtered to your events |
| Autopilot panel (3 rules, log line) | Folds into the "Autopilot · watching" chip, which opens the **Autopilot modal**. Also a block on Protect |
| Holdings table | Moves to Portfolio |
| Allocation donut | Moves to Portfolio |
| Accounts list | Moves to Portfolio |
| "Moving now in Explore" (4 market cards) | Removed from Today. It stays on Explore |

## 2. Portfolio (new tab)

Primary blocks:
1. **Title row**: "Your portfolio" (Halant 38), total $124,977 with day change, and range toggle. On the right, a
   secondary "Exposure map" chip that opens the **Exposure modal**.
2. **Holdings** (left, ~956 wide): the v3 Holdings table, moved from Today. Tabs All 8 / Stocks 3 / Crypto 3 / Cash 2.
   Columns: logo + name · account, price, 24h, 7D sparkline, value, weight %, risk (bad-case share, as a small bar plus
   $), and the event that moves it (painting thumb + %). A row opens the **Holding modal**.
3. **Allocation** (right, 400): the v3 donut. A toggle switches between asset class and account. A slice filters
   the Holdings tabs.
4. **Accounts** (right, under Allocation): the v3 accounts list with logos and values. Footer: "+ Add account" is the
   one accent CTA on this page and opens the connectors gallery modal. A row opens the **Account modal**.

## 3. Future

Primary blocks:
1. **Title band** "Your future": the v3 header with the astrolabe and the 30D/90D/1Y toggle. "Stamp risk receipt on
   Solana" moves to Avatar menu > Proof of risk (**Proof modal**).
2. **What if you're right?**: the v3 belief composer with its event chips (unchanged).
3. **Your next 90 days**: the v3 two-world cone (today's odds vs. the chosen belief) with its 4-stat strip. On the right
   is the "If a recession hits −$3,964" card: where it hits (5 holding bars), "Pay $593 → get $2,000", and one accent
   "Protect against this world", which opens the **Move modal**. A holding bar opens the **Holding modal**. The link
   "All events × holdings →" opens the **Exposure modal**.
4. **All 20,000 simulations**: the v3 histogram at full width with the Live ms chip ("Ran just now in 7.9 ms"). "What drives
   the bad tail" is no longer a block: the strip under the histogram shows the top 3 drivers as one line, and clicking
   the bad 5% bars or "What drives it" opens the **Simulations modal**.

| v3 Future block | v3r |
|---|---|
| Header with astrolabe + range | Stays (1) |
| "Stamp risk receipt on Solana" | Moves to the Avatar menu > **Proof modal** |
| What if you're right? composer | Stays (2) |
| Your next 90 days cone + 4 stats | Stays (3, left) |
| "If a recession hits" world card | Stays (3, right). Its CTA opens the **Move modal** |
| All 20,000 simulations histogram | Stays (4) |
| What drives the bad tail | Folds into the **Simulations modal** |
| Exposure map (heatmap) | Folds into the **Exposure modal** (from Future 3 and Portfolio 1). The one row for a holding also appears in the **Holding modal** |

## 4. Protect

Primary blocks:
1. **Title row** "Protection" with the Cover 25 / 50 / 100% toggle on the right.
2. **Coverage band**: the v3 summary (22% gauge = bad case covered 0% → 22%, bad 90 days now/with the plan bars, you pay $750 over 90 days,
   margin $2,130 comes back, upside kept 81%).
3. **Protection options** (left): the v3 table of 4 events, biggest risk first. A row's "Review" opens the
   **Move modal** (the hedge ticket). The "Selected · Pay $460 → get $2,000" block folds into that modal.
4. **Autopilot** (right): the v3 rule list with toggles. "+ New rule" opens the **Rule modal**, a rule row opens the
   **Rule modal** filled in, and "Manage" opens the **Autopilot modal**.

| v3 Protect block | v3r |
|---|---|
| Title + cover toggle | Stays (1) |
| Coverage band | Stays (2) |
| Protection options table | Stays (3). Rows open the **Move modal** |
| Selected detail (outcome bars, "Protect for $460", "Let Autopilot watch it") | Folds into the **Move modal**. "Let Autopilot watch it" becomes a side action in the modal footer |
| 3-step strip "Pay once → The event decides → If it happens" | Removed (process pitching) |
| Autopilot panel | Stays (4, right) |
| Notifications panel | Moves to the bell popover `N5AHvb` |
| Risk receipts panel | Moves to the Avatar menu > **Proof modal** |

## 5. Autopilot (v3 panel Z2Bzt)

It is no longer a page or a panel of its own. The pieces go to these places:
- Header with telescope, "Prepares protection. You sign." (status "Watching"; every rule switch is labelled "Watching"), and the status line: become the **Autopilot modal** header
  (telescope as the thumb).
- New rule composer (When event > 40% / Then Prepare cover · Notify me / Save rule): the **Rule modal**.
- Your rules: Protect block 4, plus the left column of the **Autopilot modal**.
- Activity: the right column of the **Autopilot modal**, plus the "Autopilot log" tab in the bell popover.

## 6. Mobile Today (v3 nuYfK, 390)

Blocks: compact top bar (logo, search, bell, avatar); net worth, cone and range; the status chips as one row you can
scroll sideways; the Plan Summary card (Review the plan) followed by the two move cards, swiped sideways; Coming up as
3 rows plus "All". Holdings and "Moving now" are removed (they live on Portfolio and Explore). Tab bar: Today · Portfolio ·
Future · Protect · Ask. Explore is reached from search and from "All events". Every modal opens as the bottom sheet
`NPv7O` (92% height, drag handle), with the same content stacked: key numbers box, bars, facts, then footer with
"Not now" + accent.

## 7. Detail modals (all follow the hedge ticket: `v3r / Detail Modal` TlF0y)

Common frame: 760 wide (1040 for the Exposure modal), centred over the page. The page is dimmed by a #000000A6 scrim
with a 6 px background blur. The modal has radius 18, fill #121110, a 1 px #2E2B27 stroke, and shadow 0 30 80 #000000B3.
- Header (111): a 56 px painting thumb (or logo / gold object), a mono eyebrow (KIND · venue), a Halant 26 title, a mono
  meta line, and a 36 px close X.
- Body: two columns of 338 px, with 28 px sides and a 28 px gap. Left = the key number box + choices + slider.
  Right = visual outcome bars + a small facts table (max 3-4 rows).
- Footer (72): quiet side actions on the left (icon + label); "Not now" (secondary) and ONE accent CTA on the right.
- Fine print: one mono 10 px line: "YOU SIGN EVERY TRADE · WE NEVER HOLD FUNDS · ... · NOT ADVICE".

| Modal | Opened from | Left column | Right column | Footer |
|---|---|---|---|---|
| **Move** (built) | plan card / Review, Protect option row, Future world card CTA | Event cover: You pay $593 → You get $2,000 if it happens. Hedge (perp): Margin · comes back $2,130 → pays ~$117 per $1k BTC falls, funding ~$3/day. Choices Event cover / Hedge / Sell some; cover slider | Outcome bars (if it happens / if it doesn't, or for a hedge: if BTC falls 20% / rises 10%, without/with); facts: Details row (tokens or perp size, small), funding or "if it doesn't happen", bad 90 days before → after. A cover improves any outcome by at most payout − cost | Share link, Sign on phone, Let Autopilot watch it · Not now · **Protect for $593** |
| **Plan** ("Cover the two risks before Jan 1") | Plan Summary CTA | You pay $750 → bad case smaller by $4,445; bad 90 days now vs with the plan (bars); margin $2,130 back, −10% chance 15 → 10%, upside kept 81% | The 2 moves plus the recession (Autopilot prepares it above 40%) as compact Decision Card Wide rows (`cvSSW` style, each with an include toggle); a row opens Move | Ask about this plan · Not now · **Sign the plan** |
| **Event** | coming-up tile, cone pin, Explore card | Big % and source (Kalshi/Polymarket), 90-day odds line, Yes ¢ / No ¢, ends · volume | "Where it hits": per-holding impact bars (logos); facts: if yes / if no for you | Open in Explore, Ask · Not now · **Cover this for $X** |
| **Simulations** ("All 20,000 simulations") | Today chips "Bad 90 days" and "20,000 simulations", Future block 4 | Histogram (bad 5% / middle / better), Live ms chip | What drives the bad tail (5 driver bars); facts: likely, bad case 1 in 20, chance of −10% | Exposure map, Stamp receipt · Not now · **Shrink the bad case** (opens Plan) |
| **Holding** | Portfolio row, Future world-card bar | Logo + value, 7D/90D sparkline, weight, account, day change | What could move it (event rows with $ impact); its protection (covered %); what-if slider ("If BTC falls 30%: −$6.4k") | Ask about BTC, Exposure row · Not now · **Protect BTC** |
| **Exposure** (1040) | Portfolio title chip, Future "All events × holdings" | Full width: the v3 exposure heatmap (events × holdings) | | Close · **Cover the worst cell** |
| **Autopilot** | Today chip "Autopilot · watching 3 rules", Protect block 4 "Manage" | Rules with toggles and "now" values | Activity log | Pause all · Not now · **New rule** (opens Rule) |
| **Rule** | "+ New rule", rule row | When: event + threshold slider (from Z2Bzt) | Then: Prepare cover / Notify me tiles; "Never trades without your signature" | Delete (edit only) · Not now · **Save rule** |
| **Account** | Portfolio Accounts row, Avatar menu > Accounts | Logo, value, sync status, connection type | Its holdings (mini rows) | Disconnect, Re-sync · **Done** |
| **Proof of risk** | Avatar menu > Proof of risk | Today's VaR and hash preview | Past receipts with Solscan links | Verify a receipt · **Stamp today's receipt** |

## 8. Components in use (`TcIxx`)

- v4: Header `lxcHa` (instance `Va6Ct`), Verdict `OBO1B`, Status Chip `LkhbH`, Live ms `hOzi5`, Glossary Tooltip `CwdDc`,
  Decision Card Wide `cvSSW` (rows inside the Plan modal), Avatar Menu `Nrxlj`, Bell Popover `N5AHvb`, Bottom sheet `NPv7O`
  (mobile only). Not used: the v4 right drawer `t1tbvr`, and the v4 Decision Card `o79eqw` on pages (v3 cards stay).
- v3, adapted: `v3r / Plan Summary` `l5u7g` (reusable; "2 moves", no item list), v3 Decision Card `n6QIzs` with a
  secondary Review button, Coming-up tile (`X5v5tu` style), and `v3r / Detail Modal` `TlF0y` (reusable; copied from the
  v3 hedge ticket `Fz3cI`).
