# App v3r demo numbers (canonical)

Every App v3r frame uses these numbers and only these. If a frame needs a number that is not here, add it here first.
Demo user: Maya. "Today" = Sun 6 Dec, evening (Autopilot checks hourly; weekly check-up Mon 7 Dec 08:00).
The backend was not running when this sheet was made, and `frontend/src/lib/fixtures.ts` uses a different price snapshot
(BTC $46,534, 9 holdings), so the Pen portfolio below (8 holdings, internally consistent) is canonical for the mockups.
The event "if it doesn't" values use the app formula (fixtures.ts / backend): impact_yes = (1-p)·Δ, impact_no = -p·Δ.

## Portfolio: $124,977.20, 8 holdings, 4 accounts

| Holding | Account | Price | 24h | Value | Weight | Share of bad 90 days |
|---|---|---|---|---|---|---|
| VWRL Vanguard All-World | IBKR | $112.41 | +0.4% | $53,016 | 42% | −$8,120 |
| BTC Bitcoin (0.2334 BTC) | Phantom | $91,240 | −3.1% | $21,293 | 17% | −$6,380 (31%) |
| USD cash | IBKR | $1.00 | 0.0% | $12,400 | 10% | $0 |
| USDC | Solflare | $1.00 | 0.0% | $11,492 | 9% | $0 |
| TSLA Tesla | Trading 212 | $348.20 | −2.4% | $10,322 | 8% | −$2,410 |
| NVDA Nvidia | Trading 212 | $142.60 | −1.9% | $9,739 | 8% | −$2,050 |
| SOL Solana | Solflare | $138.10 | −4.2% | $6,278 | 5% | −$1,420 |
| JUP Jupiter | Phantom | $0.52 | −5.0% | $437 | <1% | −$184 |
| **Total** | | | −2.53% | **$124,977** | 100% | **−$20,564** |

- Accounts (4): IBKR $65,416 (VWRL + USD) · Phantom $21,730 (BTC + JUP) · Trading 212 $20,061 (TSLA + NVDA) ·
  Solflare $17,770 (USDC + SOL). Avatar menu: "4 accounts · $124,977".
- Allocation: Stocks & ETFs $73.1k 59% · Crypto $28.0k 22% · Cash & stables $23.9k 19%.
- Bad case by class: Stocks −$12,580 (61%) · Crypto −$7,984 (39%) · Cash $0.
- Day −$3,239.59 (−2.53%) · month +$9,812.40 (+8.52%).

## The one headline risk number

**Bad 90 days (1 in 20) = −$20,564** (chip: "Bad 90 days −$20.6k · 1 IN 20"). No other "how bad can it get" number is
shown on Today or Protect headers (the old $6,147, $11,617 and +$5,124 are gone).

| Forecast, next 90 days (20,000 simulations) | Value |
|---|---|
| Likely in 90 days | $126,714 (▲1.4%) |
| Bad 90 days, 1 in 20 | −$20,564 |
| Good case, 1 in 20 | +$24,180 |
| Chance of −10% | 15% (1 in 7) |
| Chance of ending up | 56% |
| What drives the bad 90 days | AI-stock crash 34% · US recession 27% · BTC below $85k 21% · Iran airspace 9% · ordinary moves 9% |
| If a recession hits (Future what-if world) | likely $122.8k · bad 90 days −$24.1k · chance of −10% 24% · ending up 41% |
| Speed | Ran just now in 7.9 ms |

## Events: one odds value + venue, one "if it happens" $ on the whole portfolio

| Event | Venue · odds | When | If it happens | If it doesn't | Per holding if it happens (sums to total) |
|---|---|---|---|---|---|
| AI-stock crash by Jan 1 (**biggest hit**) | Polymarket 23% (▲4 this week) | Jan 1 · 26D | **−$3,987** (−3.2%) | +$1,191 | NVDA −$2,240 · TSLA −$929 · VWRL −$636 · BTC −$128 · SOL −$54 |
| US recession in 2027 | Kalshi 30% (▲2) | Dec '27 | **−$3,964** (−3.2%) | +$1,699 | VWRL −$1,540 · BTC −$1,120 · TSLA −$560 · NVDA −$470 · SOL −$274 |
| Bitcoin below $85k by Dec 31 | Polymarket 56% (▲6) | Dec 31 · 25D | **−$2,160** (−1.7%) | +$2,749 | BTC −$1,560 · SOL −$540 · JUP −$60 |
| Iran airspace closes | Polymarket 6% | Mar 31 · 115D | **−$1,506** (−1.2%) | +$96 | VWRL −$820 · BTC −$330 · TSLA −$160 · NVDA −$120 · SOL −$76 |
| Fed cuts rates in January | Kalshi 41% | Jan 28 · 53D | **+$1,240** (+1.0%) | −$862 | VWRL +$540 · BTC +$380 · NVDA +$210 · SOL +$150 · TSLA −$40 |

"Biggest hit" = largest "if it happens" loss = AI-stock crash. It is also the top driver of the bad 90 days on Future,
and first in Protect's "biggest risk first" list. Ask's other Fed-related markets: "Fed funds below 4% by March"
Polymarket 48%, "S&P 500 above 7,000 on Mar 31" Kalshi 52% (context only, not portfolio events).

## Protection (Cover 50% = half of each hit, or half of the position for a hedge)

Rule: a cover can improve any outcome by at most (payout − cost); a plan improves by at most the sum of its moves.

| Move | Where | You pay | You get | If it happens | Bad 90 days |
|---|---|---|---|---|---|
| Cover an AI-stock crash (in plan) | Jupiter · Solana | $460 | $2,000 if it happens | −$3,987 → −$2,447 | −$20,564 → −$19,024 ($1,540 smaller) |
| Hedge half your Bitcoin (in plan) | Phoenix · short BTC-PERP $10,650 (0.117 BTC, 5×) | Margin $2,130 (comes back) + funding ~$3/day (~$290 over 90 days) | ~$117 per $1k BTC falls · ~$2,130 if BTC −20% | BTC to $85k: hedge pays ~$730 | −$20,564 → −$17,659 ($2,905 smaller: pays ~$3,195 at BTC −30% minus $290 funding) |
| Cover a 2027 recession (not in plan; Autopilot prepares it above 40%) | Jupiter · Solana | $593 | $2,000 if it happens | −$3,964 → −$2,557; if not +$1,699 → +$1,106 | −$20,564 → −$19,157 ($1,407 smaller) |
| Cover Iran airspace (not in plan) | Jupiter · Solana | $45 | $750 if it happens | −$1,506 → −$801 | small |

Hedge outcomes (shown as bars): if BTC falls 20% your Bitcoin −$4,259 without, −$2,129 with; if BTC rises 10%
+$2,129 without, +$1,064 with. If BTC rises ~18%, add margin or the hedge closes. Token details live in a small
"Details" row: "2,000 YES at 23¢ · Jupiter", "2,000 YES at 30¢ · Jupiter", "Short 0.117 BTC-PERP · 5× · Phoenix".

**The plan (2 moves: the two risks before Jan 1)**

| Plan | Value |
|---|---|
| Moves | Cover an AI-stock crash + Hedge half your Bitcoin |
| Cost over 90 days | $750 ($460 + ~$290 funding) |
| Margin | $2,130 from USDC, comes back when you close |
| Bad 90 days | −$20,564 → **−$16,119** ("Bad case $4,445 smaller", gold, never green) |
| Good case 1 in 20 | +$24,180 → +$19,700 |
| Upside kept | 81% |
| Chance of −10% | 15% → 10% |
| Bad case covered | 0% → 22% (= $4,445 of $20,564) |
| Signing | 2 approvals in Phantom (Jupiter + Phoenix), you sign each |

## Status, Autopilot, wording

- Verdict (Today, Ask status line, bell dot): **amber "Mostly OK"** · "2 risks before Jan 1".
  Today sentence: "You're mostly OK. Two risks land before Jan 1, and your plan makes both smaller."
- Autopilot = "prepares protection, you sign". Status "Watching". Today chip "Autopilot · watching 3 rules".
  Rules: Recession odds > 40% → prepares cover + notifies (now 30%) · AI-crash odds +10 pts → notifies (now 23%) ·
  Every Monday 08:00 → weekly check-up (next Mon 7 Dec). Checked 19:00 · next check 20:00. Activity: Checked 3 rules,
  all quiet (today 19:00) · Recession odds 28% → 30% (today 07:40) · Prepared AI-crash cover $460, waiting for your
  signature (yesterday 14:12) · Weekly check-up sent (Mon 30 Nov).
- "20,000 simulations" / "simulated outcomes", never "futures".
- Coming-up list on mobile: "All 5".
