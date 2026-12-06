# Platform v3: "your portfolio's future, managed simply"

Status: design done (Pen + PNGs), shared contract in code (types, api, mock, stores, stubs). Builders: read sections
4 to 7. Deadline Dec 8.

## 1. Concept

- Sidereon is not a Polymarket/Kalshi terminal. It shows **what the next 90 days could do to your money** and **what to
  do about it**, priced by live prediction-market odds. Markets move to a secondary **Explore** tab.
- Features nobody else has, shown first:
  1. **Your next 90 days**: a forecast cone of the user's own portfolio value (WASM, 20k paths, 7/30/60/90 days),
     with the events that decide it pinned on the timeline (painting thumb + %).
  2. **Your plan**: 2-3 ranked steps, each a card with PAY -> GET and BAD CASE now -> after bars. One tap opens the
     existing hedge ticket. Nothing trades without the user's signature.
  3. **What if you're right?**: type a belief or tap a chip; the cone redraws in terracotta in ~8 ms.
  4. **Protection, not "hedging"**: "Pay $460 now, get $2,000 if it happens", coverage gauge, with/without bars.
  5. **Autopilot**: rules ("Recession odds > 40% -> prepare cover + notify me", "Every Monday 08:00 check-up")
     evaluated on refresh. They produce notifications and prepared tickets, never trades.
- **Visual-first rule (user feedback on the first v3 draft):** keep the App v2 visual language (paintings, logos, gold
  objects, ticker tape, charts, serif numbers). Every card leads with a visual. No paragraphs: labels and numbers,
  at most 8 words per line and 2 lines per item. Before/after is shown as bars and coloured deltas, never as a sentence.

## 2. Information architecture

| Nav (desktop top bar, mobile bottom bar) | Route | Replaces | Icon (phosphor) |
|---|---|---|---|
| Today | `/app` | Home (Portfolio.tsx) | house |
| Future | `/app/future` | Risk | chart-line-up |
| Protect | `/app/protect` (+ `/app/protect/autopilot` opens the Autopilot sheet) | Hedges | shield-check |
| Ask | `/app/ask` | Ask (unchanged) | sparkle |
| Explore | `/app/explore`, `/app/explore/:marketId` | Markets, Market detail | compass |

- Redirects (keep old links working): `/app/markets[/:id]` -> `/app/explore[/:id]`, `/app/risk` -> `/app/future`,
  `/app/hedges` -> `/app/protect`, `/app/signals/*` -> `/app/explore/*`.
- Accounts, Connect, Developers stay under the avatar menu. Header search placeholder: "Ask anything or search an event".
- The bell in the top bar opens the notification list (Autopilot). Unread dot = `unreadCount(...) > 0`.
- First visit with no holdings: `/app` shows Onboarding (unchanged gate). Today never renders empty cards.

## 3. Screens (in order, top to bottom)

### Today (`/app`), Pen `XuXcl`, `docs/design/app-v3/today.png`
1. **Header**: "Good evening, Maya" (serif) + mono line (date, accounts, synced). Right: account logo stack + "4
   accounts / ALL SYNCED", `btn-secondary` "+ Add account".
2. **Row A**: left, *Net worth + next 90 days* card: big `$124,977.20`, today/month deltas, horizon tabs 7D 30D 60D 90D 1Y,
   **ForecastCone** (1M history + cone + event pins), stats strip: LIKELY IN 90 DAYS, BAD CASE (1 in 20), CHANCE OF
   -10%, PROTECTED `0% · Protect ->`. Right, *Plan summary* card: gold coins, eyebrow "SIDEREON'S PLAN · 3 STEPS",
   big green `+$5,644` "BETTER BAD CASE", bad case now/with plan bars, COST / -10% CHANCE / UPSIDE KEPT, 3 step rows
   (thumb, label, cost, `+$` chip), the view's one accent CTA "Review the plan" (scrolls to the plan row).
3. **Your plan**: title + chip "CHECKED 08:00 · AUTOPILOT ON", 3 **DecisionCard**s.
4. **Row Coming**: left "Coming up for your money": axis with dots + 5 **ComingUp** nodes (date, painting, short
   title, big %, $ impact chip). Right "Autopilot" card: ON chip, 3 **RuleRow**s, last-check strip.
5. **Row B**: Holdings table (v2, unchanged) | Allocation donut + Accounts list (v2, unchanged).
6. **Moving now in Explore**: 4 v2 MarketCards, link "Open Explore ->".
- Data: `fetchOverview` (portfolio, events, sim, history), `useForecast()` (cone), `timelineEvents(overview.events)`,
  `usePlan().load()`, `useAutopilot().load()`, trending markets (existing). 0 requests on revisit (stores cache).
- Empty plan (no steps): Plan summary shows "Nothing urgent" + green check, plan row hidden.

### Future (`/app/future`), Pen `FF7lk`, `future.png`
1. **Header band** (astrolabe): "Your future", "20,000 futures of your holdings · priced by live odds", horizon 30D/90D/1Y,
   `btn-secondary` "Stamp risk receipt on Solana" (existing AttestDialog).
2. **What if you're right?** card: **BeliefComposer** (input "I think..." + "See my future", chips with painting
   thumbs + YES/NO). Chips = top events (tap toggles YES -> NO -> off); free text -> `api.belief()` (existing LLM) ->
   `direction` + top market -> override.
3. **Cone row**: "Your next 90 days" cone with legend TODAY'S ODDS / IF <BELIEF>; compare strip (MOST LIKELY, BAD CASE,
   CHANCE OF -10%, CHANCE OF ENDING UP as `a -> b`). Right **InThatWorld** card: event painting, big `-$14,212 -11.4%`,
   WHERE IT HITS (logo, bar, $), cover box "Pay $593 -> get $2,000", accent CTA "Protect against this world"
   (`openHedge(marketId)`).
4. **All 20,000 futures** histogram (v2) | What drives the bad tail (v2).
5. **Exposure map** full width (v2).
- Data: `useForecast({ overrides })`, `useWhatIf` (histogram), overview events. Belief text uses POST /ask/belief.
- No belief selected: no overlay; InThatWorld shows the biggest event's world by default.

### Protect (`/app/protect`), Pen `hMuMX`, `protect.png`
1. Header "Protection", "Pay a little now. Get paid if it happens.", COVER 25/50/100% segmented (quote coverage).
2. **Overview** card: **CoverageGauge** (62% with plan), "COVERED 0% -> 62%", bad case unprotected/protected bars,
   YOU PAY / PAYS BACK UP TO / UPSIDE KEPT.
3. Left: **Protection options** (v2 suggested-hedges rows: painting, event, IF IT HAPPENS, YOU GET, YOU PAY, Review),
   **selected** card "Pay $460 -> get $2,000 if it happens" with **ProtectionBars** (IF IT HAPPENS / IF IT DOESN'T,
   without vs protected), accent "Protect for $460", secondary "Let Autopilot watch it" (creates an odds rule),
   **HowItWorks** strip: 1 PAY ONCE (coins) -> 2 THE EVENT DECIDES (painting, date, %) -> 3 IF IT HAPPENS (compass).
4. Right: Autopilot card (RuleRows, "+ New rule" -> sheet), Notifications card (NotificationList), Risk receipts (v2).
- Data: `usePlan` (overview numbers, steps), risk events + `api.hedgeQuote` per row (existing), `useAutopilot`.

### Autopilot sheet (`/app/protect/autopilot`, right sheet 560 px), Pen `Z2Bzt`, `autopilot.png`
Header (telescope, "Autopilot" + master toggle, "Watches your money. You approve.", mono status). NEW RULE: WHEN
(event painting + name + venue/now chip + big `> 40%`, slider with NOW marker), THEN tiles (Prepare cover, Notify me),
"Save rule" + "Never trades without your signature". YOUR RULES (RuleRows). ACTIVITY (icon dots + mono times).
Templates for the WHEN picker: odds above/below (pick an event from top events), odds move N pts, bad case worse
than $X, every Monday 08:00.

### Mobile Today (390), Pen `nuYfK`, `mobile-today.png`
Net worth + compact cone + horizon tabs + 3 stats, Plan summary card (accent CTA), Coming up (3 v2 event rows), Holdings,
Moving now carousel. Bottom nav: Today, Future, Protect, Ask, Explore.

### Explore (`/app/explore`)
Markets.tsx and MarketDetail.tsx as they are (v2 visuals), renamed and moved under Explore. Market detail keeps its
what-if slider; add a "See it in Future" link that opens `/app/future?belief=<marketId>:<yes|no>`.

### Components sheet, Pen `RdXWc`, `components.png`
Forecast cone, Decision card, Belief composer, Protection bars, Coverage gauge, Coming-up node, Autopilot rule row.

## 4. Pen frames and PNGs

All in `sidereon.pen`, canvas area x 0..5670, y 30000..33480.

| Frame | id | position | PNG |
|---|---|---|---|
| App v3 / Components | RdXWc | 0, 30000 (1600x800) | docs/design/app-v3/components.png |
| App v3 / Today | XuXcl | 0, 30900 (1440x2580) | docs/design/app-v3/today.png |
| App v3 / Future | FF7lk | 1540, 30900 (1440x1932) | docs/design/app-v3/future.png |
| App v3 / Protect | hMuMX | 3080, 30900 (1440x1452) | docs/design/app-v3/protect.png |
| App v3 / Autopilot | Z2Bzt | 4620, 30900 (560x918) | docs/design/app-v3/autopilot.png |
| App v3 / Mobile Today | nuYfK | 5280, 30900 (390x2061) | docs/design/app-v3/mobile-today.png |

Reusable Pen components: `v3 / Forecast Cone` t9wbSn, `v3 / Decision Card` n6QIzs, `v3 / Belief Composer` GCV4o,
`v3 / Rule Row` Rd7di, `v3 / Protection Bars` sFYXX, `v3 / Coverage Gauge` Ej757, `v3 / Coming Up Node` X5v5tu.
Design tokens (from v2): page #0E0D0C, card #161514, line #2A2724, warm line #3A3229, text #F4F2EE / #A9A49B /
#8C8880, gold #E3C79A, bronze #C69A5B / #A8763F, loss #D9775C, gain #8FBF8A; Halant (numbers, titles), Inter (labels),
Geist Mono (eyebrows, captions, letter-spacing 0.8).

## 5. API contract

Types: `frontend/src/lib/types.ts` section "platform v3" (source of truth; backend pydantic models mirror it).
Client: `v3Api` in `frontend/src/lib/api.ts`. Mock: `frontend/src/lib/mock.ts` section "platform v3" (works with no
backend, and against a backend without these routes: 404 -> mock, like every endpoint).

**Forecast cone: no endpoint.** `useForecast()` (`src/app/hooks/useForecast.ts`) runs four `useWhatIf` horizons on the
cached `/api/risk/model` (WASM; offline demo sim; `/risk/simulate` fallback). Pins: `timelineEvents(overview.events)`
(market `end_date`, worst-side impact). Zero extra requests.

| Method | Path | Request | Response |
|---|---|---|---|
| GET | `/api/plan?horizon_days=90&coverage=0.5` | - | `PlanResponse` |
| GET | `/api/autopilot/rules` | - | `AutopilotRule[]` |
| POST | `/api/autopilot/rules` | `AutopilotRuleInput` | `AutopilotRule` (201) |
| PATCH | `/api/autopilot/rules/{id}` | `Partial<AutopilotRuleInput>` | `AutopilotRule` |
| DELETE | `/api/autopilot/rules/{id}` | - | `{ "ok": true }` |
| POST | `/api/autopilot/run` | - | `AutopilotRunResult` |
| GET | `/api/notifications?limit=30` | - | `AppNotification[]` (newest first) |
| POST | `/api/notifications/read` | `{ "ids": string[] \| null }` (null = all) | `{ "ok": true }` |

All session-scoped by `X-Sidereon-Session` (same as accounts).

### GET /api/plan
```json
{
  "horizon_days": 90, "start_value_usd": 124977.2,
  "baseline":  { "p50_usd": 126714, "p5_usd": 104413, "bad_case_usd": -20564, "prob_loss_10pct": 0.15 },
  "with_plan": { "p50_usd": 126190, "p5_usd": 110057, "bad_case_usd": -14920, "prob_loss_10pct": 0.09 },
  "gain_usd": 5644, "cost_usd": 1053, "payout_usd": 4000,
  "coverage_now": 0, "coverage_with_plan": 0.62, "upside_kept": 0.93,
  "steps": [{
    "id": "protect:kalshi:KXRECSSNBER-27", "rank": 1, "kind": "protect",
    "title": "Cover a 2027 recession", "caption": "HITS VWRL · BTC · TSLA",
    "image": null, "category": "Economy", "prob": 0.3,
    "market_id": "kalshi:KXRECSSNBER-27", "symbol": "VWRL", "symbols": ["VWRL", "BTC", "TSLA"],
    "before": { "...": "PlanMetrics" }, "after": { "...": "PlanMetrics" }, "gain_usd": 3584,
    "cost_usd": 593, "payout_usd": 2000, "quote": { "...": "HedgeQuote (POST /hedge/quote shape)" },
    "trade": null, "venue": "jupiter", "cta": "Review"
  }, {
    "id": "rebalance:NVDA", "rank": 3, "kind": "rebalance", "title": "Trim Nvidia into USDC",
    "caption": "TRADING 212 · 8% → 5%", "symbols": ["NVDA", "USDC"], "gain_usd": 520, "cost_usd": 0,
    "trade": { "symbol": "NVDA", "into": "USDC", "amount_usd": 3250, "from_weight": 0.08, "to_weight": 0.05, "account_label": "Trading 212" },
    "cta": "Show me", "...": "..."
  }],
  "generated_at": "2026-12-06T08:00:00Z"
}
```
Backend algorithm (reuse, no LLM, < 1.5 s cold, cached 5 min per analysis key + horizon + coverage):
- `a = risk.analysis(session, fast=True)`; baseline = `sim_inputs(a, horizon, {}, [])`, 20k paths, the model's seed.
- Protect candidates: top 4 events by worst-side loss. `quote = hedge.quote(HedgeQuoteRequest(market_id, coverage))`;
  after = same inputs with `hedges=[{market_id, side, shares, price}]` (already supported by `RiskService.sim_inputs`).
- Rebalance candidate: the non-cash holding with the biggest weight above 28% (or the biggest tail contributor),
  trimmed to 25% into USDC (modify `values`), same seed.
- Keep steps with `gain_usd >= max(50, 0.5% of |bad_case|)`; at most 2 protect + 1 rebalance; rank by `gain_usd`.
  `with_plan` = one run with all kept steps together. `upside_kept` = (p95 with plan - start) / (p95 - start).
- `coverage_now`: protection already held (Polymarket/Jupiter outcome positions on the bad side of the top-3 events)
  / top-3 worst losses. The UI shows `max(coverage_now, client-placed hedges)` (risk store `hedges`).
- Copy is templated: protect `Cover {short event}` (side NO: `Cover no {short}`), caption `HITS A · B · C`; rebalance
  `Trim {name} into USDC`, caption `{ACCOUNT} · {from}% → {to}%`. No portfolio: 200 with `steps: []`, zeros.

### Autopilot
- Rule triggers (`RuleTrigger`): `odds_above` / `odds_below` {market_id, threshold 0..1}, `odds_move` {market_id,
  points, window_hours}, `bad_case_below` {usd < 0, horizon_days}, `schedule` {every day|week, weekday 0-6, hour}.
  Actions: `notify`, `prepare_protection` (odds triggers only).
- The server decorates each rule: `label` ("Recession odds > 40%"), `action_label` ("PREPARE COVER · NOTIFY"),
  `status` ("NOW 30%", "MON 8 DEC", "-$20.6K"), `icon` (bell-ringing | trend-down | shield-warning | calendar-check),
  `image` (event image). Max 20 rules per session; odds triggers must reference an indexed market (404 otherwise).
- Evaluation (`POST /autopilot/run`, and lazily inside `GET /notifications` when the session's last run is > 10 min
  old): odds from the market index, bad case from the cached analysis (fast). A condition rule fires at most once per
  24 h; a schedule once per due slot. `prepare_protection` computes a quote and the notification's action is
  `{type: "open_step", step_id: "protect:<id>", market_id, label: "Review"}`; it never builds or sends a transaction.
- New session with holdings: seed 3 rules (biggest-risk event odds > max(prob + 10 pts, 40%) -> prepare + notify;
  every Monday 08:00 check-up; bad case worse than 1.25x today's -> notify).
- Storage: SQLite tables `autopilot_rules` (id, session, trigger_json, actions_json, enabled, created_at,
  last_checked_at, last_fired_at) and `notifications` (id, session, kind, rule_id, title, caption, image,
  action_json, created_at, read), appended to `app/core/db.py` schema.
- Notification copy: title <= 7 words ("AI-crash cover is ready"), caption mono ("PAY $460 → GET $2,000").

### Client state (already in code)
- `src/app/store/plan.ts`: `usePlan` (cached per portfolio + horizon + coverage, TTL 5 min, `dismiss(stepId)`),
  `useAutopilot` (rules + notifications, runs rules at most every 10 min, optimistic toggle), `unreadCount`.
- `src/app/hooks/useForecast.ts`: `useForecast({horizons?, overrides?, preview?})`, `toForecastPoint`, `timelineEvents`.
- Stubs with final props in `src/app/components/v3/`: `ForecastCone`, `DecisionCard`, `RuleRow`, `NotificationList`.

## 6. Work packages (disjoint file ownership)

Shared files `src/lib/types.ts`, `src/lib/api.ts`, `src/lib/mock.ts` are done. Packages do not edit them, except
appending fields marked `// v3:<package>` after telling the others (backend may add optional fields only).
`src/app/app.css` and `src/app/store/ui.ts`: append-only, one commented section per package.

**A. backend**: `backend/app/api/plan.py`, `backend/app/api/autopilot.py` (rules, run, notifications, read),
`backend/app/services/plan.py`, `backend/app/services/autopilot.py`, `backend/app/domain/models.py` (append the v3
models), `backend/app/services/interfaces.py` (append), `backend/app/deps.py` (append `plan`, `autopilot`),
`backend/app/main.py` (append "plan", "autopilot" to ROUTERS), `backend/app/core/db.py` (append 2 tables + repos),
`backend/app/mcp_server.py` (append tools `get_plan`, `list_autopilot_rules`), `backend/tests/test_plan.py`,
`backend/tests/test_autopilot.py`, `docs/ARCHITECTURE.md` (append the endpoints). Python only via `uv run --no-sync`.

**B. shell + today**: `src/app/AppRoot.tsx`, `src/app/routes.ts`, `src/app/components/Shell.tsx` (nav labels/icons,
mobile bottom nav, bell popover using `NotificationList` + `useAutopilot`), `src/app/components/CommandPalette.tsx`,
`src/app/screens/Today.tsx` (new), `src/app/screens/Portfolio.tsx` (retire; reuse its pieces), `src/app/screens/Onboarding.tsx`,
`src/app/screens/Accounts.tsx`, `src/app/components/v3/PlanSummary.tsx`, `src/app/components/v3/ComingUp.tsx`,
`src/app/components/v3/AccountsStack.tsx`, `src/app/store/ui.ts` (owner), `src/app/motion/*` (owner, if needed).
Imports ForecastCone (C), DecisionCard + RuleRow + NotificationList (D) through the stubs' props.

**C. future + explore**: `src/app/screens/Future.tsx` (new, from Risk.tsx), `src/app/screens/Risk.tsx` (retire),
`src/app/components/v3/ForecastCone.tsx` (replace stub), `src/app/components/v3/BeliefComposer.tsx`,
`src/app/components/v3/InThatWorld.tsx`, `src/app/hooks/useForecast.ts` (owner from now), `src/app/hooks/useWhatIf.ts`,
`src/app/components/Histogram.tsx`, `src/app/components/RiskKit.tsx`, `src/app/screens/Markets.tsx`,
`src/app/screens/MarketDetail.tsx` (Explore titles, links `/app/explore/...`, "See it in Future"), `src/app/screens/Ask.tsx`.

**D. protect + autopilot**: `src/app/screens/Protect.tsx` (new, from Hedges.tsx), `src/app/screens/Hedges.tsx`
(retire), `src/app/components/HedgeTicket.tsx`, `src/app/components/AttestDialog.tsx`,
`src/app/components/v3/DecisionCard.tsx`, `RuleRow.tsx`, `NotificationList` in `Notifications.tsx` (replace stubs),
`src/app/components/v3/ProtectionBars.tsx`, `CoverageGauge.tsx`, `HowItWorks.tsx`, `AutopilotSheet.tsx`,
`RebalanceSheet.tsx` ("Show me" on a rebalance step: the trade in numbers + "Open Trading 212"), `src/app/store/plan.ts`
(owner from now), `src/app/store/risk.ts` (append only: placed hedges feed coverage).

Rules for all: visual-first copy limits (section 1); buttons v3 (`.btn`, one accent per view); transform/opacity
motion only, no hover glow; keep caching (0 API calls on revisit, idle rAF 0); `npx tsc -b` passes at every merge.

## 7. Landing-relevant note

Use real app frames, not mock-ups: crop from the Pen frames above (or screenshot the built screens).
- "Connect": Today header logo stack (`XuXcl`, Accounts Stack) and the v2 Accounts list card; Welcome-Connect `DQCfZ`.
- "Foresee": the Forecast Cone (`t9wbSn`) or the Today net-worth card (Row A, left); Coming-up row (painting nodes).
- "Act / protection made simple": a Decision Card (`n6QIzs`, PAY -> GET + bad-case bars), Protect "How it works" strip
  (coins -> event -> compass) and Protection Bars (`sFYXX`), Coverage Gauge (`Ej757`).
- "What if you're right?": Future Belief composer (`GCV4o`) + cone with terracotta overlay + "In that world" card.
- "Automation": Autopilot sheet (`Z2Bzt`) or the Today Autopilot card (3 rule rows with toggles).
