# 05: Data inventory: what we can actually download today, how much, how clean

Measured on 2026-12-06 (UTC) with real requests from this machine, with no API keys and a generic User-Agent. The probe
scripts are in `data_probe/scripts/` and the raw samples (about 150 MB, untrusted) are in `data_probe/raw/`.
Tags: **[measured]** = counted from our own requests today; **[est]** = extrapolated from a measured sample (method given);
**[docs]** = the vendor's own page, read today; **[3rd]** = a dataset card or third-party page.

Context (user, 2026-12-06): Sidereon is open-source and free (non-commercial). We do **not** redistribute any venue's raw
data; our pipeline fetches it itself. The hackathon ends 2026-12-08, so this plans a **one-off pull** to fit coefficients
once. There is no refresh pipeline.

---

## TL;DR

1. **Polymarket is the main calibration set, but only from 2023 on.** The CLOB `prices-history` endpoint returned
   **nothing for any of the 91 markets created 2020-2022** we tried (0/91, all volume buckets). For 2023-2026 the daily
   series (`interval=max&fidelity=1440`) came back for 95% of short markets and **75/75 long-lived markets**, with
   median day coverage 1.0. Hourly data works only through `startTs/endTs` windows of **<= 14 days** (longer windows
   return HTTP 400 "interval is too long"). Chunked that way it gave 75/75 complete hourly series (~24 points/day).
   `interval=max&fidelity=60` is empty for anything older than a few weeks.
2. **Hard counts.** Polymarket has ~6.3M markets in total [est], 98% of them closed. Created before 2026 we counted
   **274,065 closed markets** [measured, full walk]. After excluding sports and crypto price ladders, the 2023-2025 CLOB
   era leaves **34,979 resolved markets with volume >= $10k** [measured] (8,225 of them lived >= 45 days), plus about
   **78k more created in 2026** [est, +-10k]. Kalshi has **~5.4M settled non-parlay markets** [est] (dataset card: 17.5M
   including parlays, to Jan 2026), but they are dominated by sports, 15-minute crypto and index ranges. Macro series are
   few but clean (KXFED 424 markets / 42 meetings, KXCPI 534 / 65, KXPAYROLLS 441 / 45, KXINX 24k). Manifold has **199,473
   markets, 60,065 resolved binary YES/NO with >= 10 traders** [measured, full walk] (play money). Metaculus has
   **~11.7k resolved posts** [measured by offset search], but resolutions and history are null without an upgraded token.
   PredictIt keeps only the last 90 days of daily bars per market.
3. **Labels are reliable.** Polymarket's final `outcomePrices` are decisive (one leg >= 0.99) for 99.7% of closed
   markets. 0.22% resolved 50-50, and 0.06% (2020-23 AMM era) have "0,0". Polymarket neg-risk events sum to 1 in
   11,592 of 11,619 cases. Manifold binary: CANCEL 8.1%, MKT (partial) 2.1%. Kalshi `result` is yes/no/scalar with
   `status=finalized`.
4. **Prices.** Yahoo `v8/chart` with explicit `period1/period2` gives full daily OHLC + adjclose + dividends/splits back
   to 1962-1993 for US names, with **0 missing sessions vs the SPY calendar since 2000** for all 27 US tickers. Two traps:
   (a) `range=max` silently returns **monthly** bars; (b) **delisted tickers 404** (SIVB, FRC, TWTR, ATVI) and
   **recycled tickers return a new company** (BBBY from 2026-07-17, FB = an ETF since 2025-06-26), so survivorship bias
   is real. CoinGecko keyless is capped at 365 days. Binance spot klines (from 2017) and Coinbase candles (from 2015)
   work keyless here. FRED CSV, ALFRED vintages, the Cboe VIX CSV and the Fed FOMC pages all work keyless. BLS blocks bots
   (403), but the BLS API v1 works. Access is not permission: see point 5 and the Licences section.
5. **Licences reshape the plan (provider ToS quoted below).** We may train on and publish weights from Polymarket
   (informal OK from a Polymarket dev, non-commercial), Manifold (non-commercial allowed), Binance Vision bulk data
   (CC BY-NC-SA 4.0) and Fed/BLS/Treasury (public domain). **Kalshi, Metaculus, FRED/ALFRED, Coinbase and Tiingo
   explicitly forbid ML/model training even for non-commercial use.** Yahoo is unclear and leans no (automated access
   banned). Alpha Vantage ("personal, non-commercial", no ML clause) is the most permissive equity source we found.
6. **Keys:** none is needed to pull the core data. The one worth asking for is a free **Alpha Vantage key**, as the
   licence-cleaner equity/ETF price source (25 requests/day). A FRED key is no longer useful (its ToS bans training).
   Metaculus is only worth it with written permission + the unrestricted tier. Details at the end.

---

## Summary table

| Source | What | Auth | Volume (resolved / series) | History depth & granularity | Grade | Licence (train / publish weights) | Use for |
|---|---|---|---|---|---|---|---|
| Polymarket Gamma + CLOB | market metadata, final outcomes, `prices-history` | none | ~6.3M markets [est]; 274k closed pre-2026 [measured]; 35k + ~78k non-sport/non-ladder vol >= $10k (2023-26) | 2023+: daily full, hourly via <= 14-day windows; **2020-22: none** | **A-** (2023+), D (pre-2023) | train yes / publish yes (informal OK from a Polymarket dev, Discord 2026-12-06) | (a), (b), (d) |
| Polymarket Data API v2 `/v2/trades` | trade prints by `condition` | none | all markets incl. 2022 (works) | tick | B | as Polymarket | fill gaps, VWAP |
| Polymarket on-chain (HF: moose-code, TimeSeventeen, ieshuaganocry, paperswithbacktest) | fills, splits, redemptions; daily/hourly bars | none (some gated) | 1.17B fills 2020-04/2026 [3rd] | tick, from the 2020 AMM era | B (3rd-party build) | cards say CC-BY-4.0; Polymarket terms + dev OK apply | pre-2023 gap filler (optional) |
| Goldsky Polymarket subgraphs | on-chain GraphQL | none | **deprecated, returns error** [measured] | - | F | - | do not use |
| Kalshi `/markets`, `/historical/*` | markets, results, candles (bid/ask/trade), trades | none for reads | ~5.4M settled non-parlay [est]; macro series hundreds each | 2021-06+; candles 1m/60m/1d incl. bid/ask on no-trade days | **A-** (macro/finance), C (sports/parlays) | **train no / publish no** (ML ban, written consent needed) | live display only; training only with consent |
| Manifold API | markets, bets (probAfter) | none | 199,473 markets; 112,560 resolved binary; 60,065 YES/NO with >= 10 traders | 2021-12 to today; per-bet | B- (play money, sparse) | train yes / publish yes (non-commercial) | (a) secondary calibration |
| Manifold dumps | bets 1.01 GB, markets 91 MB (zip) | none | through 2024-07-06 | per bet | B- | "personal and non-commercial use only"; train yes | bulk alternative |
| Metaculus API | questions, community forecasts | **token required**; default tier returns nulls | ~11.7k resolved posts | per forecast (only with an upgraded tier) | D without upgrade | **train no** without written permission | none for now |
| PredictIt | contracts, daily OHLC | none | ~2.9k markets reachable [est from 14/40 ids] | **last 90 days only**, daily | C | likely yes, attribution | minor |
| Yahoo v8 chart | daily OHLCV, adjclose, divs, splits | none (browser UA) | any listed ticker; delisted = 404 | 1962+ for old US names; intraday limited | **A-** live names, survivorship-biased | **unclear, leaning no** (automated access banned) | (b), (c) if the risk is accepted |
| Stooq | daily CSV | - | **JS bot wall** [measured] | - | F | personal non-commercial (archive copy) | do not use |
| Tiingo | EOD prices incl. delisted | free key | ~65k tickers [docs, not verified] | 1962+ | (not tested: no key) | **no** (bans even regressions) | none |
| Alpha Vantage | daily | free key (`demo` only for IBM) | - | IBM 1999-11-01+ (6,815 days) with demo | B | likely yes (personal non-commercial, no ML clause); 25 req/day free [docs] | (b), (c): licence-cleaner equity source |
| CoinGecko | crypto prices | keyless = **365 days max** | ~all coins | 365 d keyless | C for history | unclear ("derive from" banned) | avoid |
| Binance spot klines | crypto OHLCV | none (`api.binance.com` and `data-api.binance.vision` both 200 here) | all USDT pairs | BTCUSDT 1d from 2017-08-17; bulk monthly zips | A | bulk zips: yes, CC BY-NC-SA 4.0 | (c) crypto |
| Coinbase Exchange candles | crypto OHLCV | none | USD pairs | BTC-USD from 2015/2016; 300 candles per call | A | **no** (ML ban) | none |
| Kraken OHLC | crypto | none | - | **last 720 bars only** | C | not checked | not for history |
| FRED (fredgraph CSV) | macro series | none for CSV; key for API | VIXCLS, DGS10 16,938 rows from 1962, CPIAUCSL 1947+ | daily/monthly | A | **no** (ML ban incl. non-commercial) | none: use BLS/Fed/Treasury |
| ALFRED vintages CSV | point-in-time macro | none | CPIAUCSL as of any vintage date | monthly | A | **no** (it is FRED) | none |
| Cboe VIX_History.csv | VIX OHLC | none | 9,331 rows 1990-01-02 to 2026-12-04 | daily | A | unclear, leaning no | optional, or use realised vol |
| Fed FOMC pages | meeting dates, statements | none | 2021-2027 on calendar page (48 statement links), `fomchistoricalYYYY.htm` before | event dates | A | US gov work | (b) event study |
| BLS | CPI/NFP release schedule | website 403 for bots; API v1 keyless OK | - | - | B (via API/FRED) | US gov work | (b) event dates |

Grades: A = complete and clean for our purpose; B = usable with known gaps; C = partial; D = mostly unusable as is; F = broken.

---

## 1. Polymarket

**Endpoints.** Gamma `https://gamma-api.polymarket.com/markets` (offset pagination **fails above offset ~1000** with
`"offset too large, use /markets/keyset"`). Keyset: `/markets/keyset?closed=true&limit=100&after_cursor=` (the limit is
capped at 100 per page, in ascending id order). Batch lookup: `/markets?closed=any&limit=100&id=..&id=..` (60 ids per call
worked). Prices: `https://clob.polymarket.com/prices-history?market=<token_id>&...`. The documented rate limits
(02-data-and-integrations.md) were never hit: the full walk ran at ~800 markets/s.

**Census [measured + est].**
- Market ids are dense from ~520,000 (2025-01) to 7.63M (2026-12-06). Below that they are sparse. A random sample of
  6,000 ids found 82.1% present, giving **~6.26M markets** in total. Of these 98% are closed and **95% were created in 2026**.
  The 2026 flood is sports (~66%) and crypto price ladders such as "Ethereum above 1,320 on December 6, 5AM ET?" (~21%).
- A full keyset walk of closed markets created before 2026 (2,741 pages, 342 s) found **274,065**: 2020: 74, 2021: 1,857,
  2022: 2,929, 2023: 3,868, 2024: 16,233, 2025: 249,104.
- A regex class split (sports / crypto price / other) of 2023-2025 gave: other 64,534 (**34,979 with volume >= $10k**,
  54,925 >= $1k), sports 101,853, crypto price 102,818. The "other" class is political, macro, tech, weather and mentions
  markets. It still contains some sports the regex misses, so treat it as an upper bound. For 2026, the sample gives
  ~749k "other" markets, ~243k of them >= $1k and **~78k >= $10k** (61 hits of 6,000 ids, so roughly +-13%).
- 8,225 "other" markets from 2023-2025 with volume >= $10k lived >= 45 days (median life 103 days). This is the core set
  for modelling how odds evolve until resolution.

**Price history: what actually comes back [measured].** Test 1 used 286 closed markets stratified by year (2020-2026) x
volume (<1k, 1k-10k, >=10k) x class. Test 2 used 75 long-lived "other" markets (25 per year, 2023-2025, volume >= $10k).

| Created | `interval=max, fidelity=1440` (daily) | `interval=max, fidelity=60` | `startTs/endTs, fidelity=60` |
|---|---|---|---|
| 2020-2022 (91 mkts) | **1/91 non-empty** | 0 | 0 |
| 2023 | 44/45; long-lived 25/25, median 83 pts, day-cover 1.0 | 0 | OK if window <= 14 d; long-lived 25/25 at ~24 pts/day |
| 2024 | 44/45; long-lived 25/25, median 135 pts | 0 | 25/25, 23.9 pts/day |
| 2025 | 43/45; long-lived 25/25, median 116 pts, p90 max gap 10 d | 0 | 25/25, 23.8 pts/day |
| 2026 | 37/45 | 7/45 (recent only) | 43/45 |

- Windows longer than 14 days fail with `{"error":"invalid filters: 'startTs' and 'endTs' interval is too long"}` (72/286
  calls). Fetch hourly data in 14-day chunks. The chunks gave 0 duplicate timestamps and 0 points outside [0, 1].
- **The series is forward-filled:** the median longest flat run in hourly data is 144 h (p90 859 h). For volatility of
  odds, use the Data API v2 `/v2/trades?condition=<conditionId>` (it works on 2022 markets, e.g. the DeSantis nomination
  market) or count "changed" hours only.
- The series' last point is on the resolved side in 73/75 long-lived markets and 134/145 overall. Series often stop
  0.1-1 day before `closedTime`; a few run past it (up to +80 d) at 0.001/1.0.
- The CLOB launched in late 2022. For 2020-2022 you need on-chain data (see the bulk section) or nothing. In practice we
  start the Polymarket training set on 2023-01-01.

**Resolution labels [measured on 274k].** Final `outcomePrices` were decisive (max >= 0.99) for 273,206 markets (99.7%),
50-50 for 600 (0.22%, voids/splits), "0,0" for 162 (2020-23 AMM-era markets, unusable) and fractional for 97. 99.99% are
binary (Yes/No legs). `umaResolutionStatuses` is mostly empty in old markets, so take the label from `outcomePrices`.
Multi-outcome events are `negRisk` groups of binaries: 11,592 of 11,619 groups have final YES prices summing to 1+-0.02.

**Point-in-time.** Gamma keeps no question/rules revision history. `updatedAt` is more than 30 days after `closedTime`
for 18,302 of 274k markets (6.7%), so metadata (descriptions, tags) is edited after the fact. Store `description` as
fetched and never use tags or `volumeNum` as features "as of" a past date. Volume fields are lifetime totals.

**Quality grade: A-** for 2023+ daily and chunked-hourly mid prices; D before 2023.

## 2. Kalshi

**Endpoints [measured].** Base `https://api.elections.kalshi.com/trade-api/v2`, with no auth for reads. `GET /historical/cutoff`
returns `market_settled_ts = 2026-10-07T00:00:00Z`. Markets settled before the cutoff live **only** under
`/historical/markets`, `/historical/markets/{ticker}`, `/historical/markets/{ticker}/candlesticks` and
`/historical/trades?ticker=`. The live paths return empty for them (e.g. `FED-23DEC-T5.25`: `/markets/trades` -> `[]`,
`/series/FED/markets/.../candlesticks` -> 404, while the historical versions return data back to 2022-11). Pages hold
up to 1,000 markets; `mve_filter=exclude` drops parlays. `/series` returns all **17,445 series** in one 22 MB call.

**Census [est, from 307 series: 18 random per category (12 for big categories) + 27 key macro series].**

| Category | Series | Settled markets [est] | Share with volume > 0 |
|---|---|---|---|
| Sports | 4,374 | ~909k | 92% |
| Crypto (15-min/hourly ladders) | 308 | >= 1.37M (capped) | 96% |
| Commodities | 122 | >= 1.41M (capped) | 30% |
| Financials (index/FX ranges) | 1,631 | ~1.25M | 10% |
| Mentions | 502 | ~51k | 99.6% |
| Entertainment | 2,666 | ~18k | 87% |
| Economics | 934 | ~14k | 76% |
| Elections | 2,711 | ~12k | 89% |
| Climate and Weather | 605 | ~8.6k | 99% |
| Politics | 2,686 | ~4.7k | 91% |
| Science/Tech, Companies, World, Health, ... | ~900 | ~6k | ~90% |
| **Total (non-parlay)** | 17,445 | **~5.4M** (3.1M with volume) | |

"Capped" means we stopped at 30k markets per series. The extrapolation from 12-18 series per category is noisy (heavy
tails), so trust the order of magnitude only. The HF card TrevorJS/kalshi-trades counts **17,464,713 markets and 154.5M
trades, June 2021-Jan 2026**, including parlays [3rd]. Results in our sample: no 649,000, yes 247,198, scalar 479; every
row `status=finalized`. We saw no void label.

**Key macro series (full counts, both endpoints) [measured]:** KXFED 424 markets / 42 meetings (2021-2026), old `FED-*`
tickers (e.g. FED-23DEC) are reachable by event ticker but not by `series_ticker=FED`. KXFEDDECISION 150 / 30;
KXCPI 534 / 65; KXCPIYOY 671 / 47; KXU3 641 / 65; KXPAYROLLS 441 / 45; KXGDP 192 / 22; KXRECSSNBER 4; KXGOVSHUT 20;
KXINX 24,188 / 1,175 daily S&P range events since 2022; KXNASDAQ100 24,423; KXEURUSD 14,880; KXWTI 14,258; KXHIGHNY
10,096. KXBTCD/KXETHD hit the 60k cap within 2026 alone.

**Candles [measured on 120 settled yes/no markets with volume > 0, random across the census series, 2021-2026;
`raw/kalshi/candles.json`]:**
- Daily (`period_interval=1440`): 102/120 non-empty. The 18 empty ones are markets that lived less than a day. Median day
  coverage 0.96, median longest gap 1 day. Only 35% of daily candles contain a trade; 3.2% have spread >= 0.5.
- Hourly (`60`, chunked to < 5,000 candles per call): 115/120 non-empty, median coverage 1.0, only 7.2% of hourly
  candles contain a trade.
- Every year 2021-2026 returned data through `/historical/...`. No errors.
- The last bid/ask mid is on the resolved side in 95/99 markets.

Candles carry `yes_bid`/`yes_ask` OHLC even on days with no trade (`price.*` is null then). Daily candles are **skipped**
on days with no activity at all (FED-23DEC-T5.25 jumps 19 days in Nov 2022). Build the probability as the bid/ask mid
and flag spreads >= 0.5 as "no information". Prices are decimal-dollar strings and sizes `_fp` strings.

**Grade: A-** for economics/finance/politics series, **C** for the sports/crypto bulk (very short life, parlays).

## 3. Manifold (play money)

**Endpoints [measured].** `https://api.manifold.markets/v0/markets?limit=1000&before=<id>` walked all **199,473 markets**
(2021-12-17 to today) in ~3 min (22 MB gz compact). Bets: `/v0/bets?contractId=&limit=1000&before=` (`probAfter` per bet).

**Counts.** Types: BINARY 142,442, MULTIPLE_CHOICE 44,241, other 12.8k. Resolved 154,082. Resolved binary 112,560:
NO 58,846, YES 42,269, **CANCEL 9,081 (8.1%)**, **MKT 2,364 (2.1%, resolved to a probability)**. By creation year:
2022 13.6k, 2023 51.4k, 2024 27.2k, 2025 10.3k, 2026 9.9k. YES/NO with >= 5 traders: 85,255; >= 10: **60,065**;
>= 20: 29,257; >= 50: 7,925. Token: almost all MANA (play money); 675 CASH (sweepcash) markets.

**Bet-series quality (220 resolved binaries with >= 10 traders) [measured]:** 220/220 non-empty, median 53.5 bets, median
life 56 days, but **median day-coverage 23%** (median longest gap 13.5 days). The last probability is on the resolved
side in 208/217. No values outside [0, 1]. Redemption bets (`isRedemption`) must be dropped. So this is a sparse, event-time
series: forward-fill to daily and keep a "days since last bet" feature.

**Dumps:** markets 91,427,545 B (2024-07-06), bets 1,014,074,842 B (2024-07-04), comments 127 MB, all from
`docs.manifold.markets/data`. Not refreshed since July 2024. The page says they are "provided for personal and
non-commercial use only" and offers separate commercial licensing that includes "AI/ML training rights".

**Grade: B-** (good labels, sparse prices, play-money incentives). Use as a secondary calibration set, never mixed
unweighted with real-money venues.

## 4. Metaculus

`https://www.metaculus.com/api/posts/?statuses=resolved` answers anonymously, but **`question.resolution` and
`aggregations.*.history` are null** and `/api/posts/{id}/download-data/` returns 403 ("Use of this endpoint is
restricted"). Since ~March 2026 Metaculus uses API tiers. The default "Restricted" token also returns null resolution and
history fields, and full data needs an "Unrestricted" tier granted on request (pmxt issue #2542 summarising Metaculus
PR #5261 [3rd]). Count: binary search on `offset` gives **~11,718 resolved posts** (>= 4,000 binary). Rate limiting
kicked in after ~15 quick anonymous calls (non-JSON responses). The HF `nikhilchandak/metaculus-binary` dataset (MIT on
the card, 3.5 MB, 2025-02) is a small static alternative. **Grade: D** without an upgraded token.

## 5. PredictIt

`/api/marketdata/all/` gives 158 open markets / 579 contracts. `/api/marketdata/markets/{id}` works for closed markets
(e.g. 7456, the 2024 presidential winner, status "Closed"). A sample of 40 random ids in 1..8,160 found 14, so ~2.9k
markets are reachable [est]. History: `/api/Public/GetMarketChartData/{marketId}?timespan=90d` and the CSV
`/Resource/DownloadMarketChartData?marketid=&timespan=90d` return daily OHLC + volume for **the last 90 days only**
(other timespans fall back to 7 days). There is no explicit outcome field: infer it from closing prices. **Grade: C.**

## 6. Prices: stocks, ETFs, indices

**Yahoo v8 chart [measured on 40 tickers].** `https://query1.finance.yahoo.com/v8/finance/chart/{sym}?period1=0&period2=<now>&interval=1d&events=div,splits&includeAdjustedClose=true`
with a browser User-Agent. ~0.6 s per call, no throttling for 80 calls.
- **Trap: `range=max&interval=1d` silently returns monthly bars** (SPY: 408 rows instead of 8,521).
- Depth: ^GSPC, KO and XOM from 1970-01-02 (14,354 rows); AAPL 1980-12-12; SPY 1993-01-29; QQQ 1999; sector ETFs
  1998-12; TLT/IEF/LQD 2002-07; HYG 2007; VUSA.L 2012; SAP.DE 1998.
- **Completeness:** for all 27 US tickers, **0 missing and 0 extra sessions vs the SPY calendar since 2000**, 0 null
  closes and 0 duplicate dates. ^VIX has 331 rows with null close on US holidays (the index trades on the Cboe calendar)
  and ^TNX has 102. VUSA.L has 2 null rows.
- **OHLC inconsistencies:** VUSA.L 151 rows and SAP.DE 152 rows have close outside [low, high] (European venue mixing).
  US tickers have none.
- **Adjustment:** `adjclose` folds in splits and dividends (first-row adjclose/close: KO 0.20, XOM 0.08, SPY 0.55).
  `close` is split-adjusted only. Splits come back as events (AAPL 5, MSFT 9, UVXY 13 reverse splits). Use `adjclose`
  for returns. Daily returns above 40% are real (GME 15, UVXY 7).
- **Timestamps:** US bars are stamped 13:30/14:30 UTC (the session open, DST-dependent). European bars are 07:00-08:00 UTC,
  crypto 00:00 UTC. Convert to the exchange-local date with `meta.exchangeTimezoneName`; never bucket by UTC date.
- **Survivorship:** SIVB, FRC, TWTR and ATVI return **404** ("No data found, symbol may be delisted"). **BBBY now returns a
  different instrument from 2026-07-17, and FB is an ETF since 2025-06-26.** Never key history by ticker alone. Store
  `(ticker, first_date, instrumentType, longName)` and reject series whose first date is after the period being modelled.
  Delisted history needs Tiingo (free key, includes delisted tickers per its docs, not verified) or acceptance of the bias
  (fine for risk models of *current* holdings; not fine for cross-sectional backtests).
- Volume: UVXY 576 zero-volume days, ^VIX/^TNX volume always 0, so do not use index volume.

**Stooq:** `stooq.com/q/d/l/?s=spy.us&i=d` returns a JavaScript bot-check page. Unusable. **Tiingo:** `{"detail":"Please
supply a token"}`. **Alpha Vantage:** the `demo` key gives IBM daily from 1999-11-01 (6,815 days); without a key it
errors. Not needed.

## 7. Prices: crypto

- **Yahoo** BTC-USD from 2014-09-17 (4,464 rows), ETH-USD 2017-11-09, SOL-USD 2020-04-10, UTC-midnight bars, no gaps.
  Over the last 299 days its close differs from Coinbase's by a median 0.02% (p99 0.23%). The max 6.5% is today's partial
  bar, so drop the current day.
- **Binance** `api.binance.com/api/v3/klines` and `data-api.binance.vision` both answered here (no geo-block from this IP;
  US IPs are blocked by Binance's own terms). BTCUSDT 1d from 2017-08-17, 1,000 bars per call. Bulk monthly zips at
  `data.binance.vision/data/spot/monthly/klines/...` (HEAD 200, ~2 KB per symbol-month for 1d).
- **Coinbase** `api.exchange.coinbase.com/products/BTC-USD/candles?granularity=86400`: 300 candles per call, history back to
  2015/2016.
- **CoinGecko keyless:** `days=max` and `market_chart/range` for 2015 both fail with error 10012: "Public API users are limited
  to querying historical data within the past 365 days." `days=365` works (366 points).
- **Kraken** OHLC returns only the last 720 bars.

## 8. Macro and event calendars

- **FRED keyless CSV** `fred.stlouisfed.org/graph/fredgraph.csv?id=` works: DGS10 16,938 rows from 1962-01-02 (723
  blank holiday rows), CPIAUCSL 1947-01 to 2026-10, FEDFUNDS, T10YIE, VIXCLS. The JSON API without a key returns
  `"Variable api_key is not set"`.
- **ALFRED vintages keyless:** `alfred.stlouisfed.org/graph/alfredgraph.csv?id=CPIAUCSL&vintage_date=2020-06-01` returns the
  series as it was known on that date. This is the point-in-time CPI.
- **Cboe** `cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv`: 9,331 rows, 1990-01-02 to 2026-12-04, OHLC.
- **FOMC:** `federalreserve.gov/monetarypolicy/fomccalendars.htm` lists 2021-2027 meetings (48 statement links of the form
  `monetaryYYYYMMDDa.htm`); `fomchistoricalYYYY.htm` covers earlier years (2015: 8 statements). The page needs an
  `Accept: text/html` header (406 without).
- **BLS:** `bls.gov/schedule/...` and the `.ics` file return 403 to scripts. `api.bls.gov/publicAPI/v1/timeseries/data/CUUR0000SA0`
  works keyless (v1: 25 queries/day, 10 years). Release *dates* are easiest from the FRED API
  `fred/release/dates?release_id=10` (needs a free FRED key) or from ALFRED vintage dates, but FRED's ToS bans training
  use. Take dates from the BLS/BEA release schedules instead (public domain; fetch via a browser-like client or the archived
  schedule pages).

## 9. Bulk alternatives (Hugging Face, measured via the Hub API)

| Dataset | Licence (card) | Size | What |
|---|---|---|---|
| moose-code/polymarket-onchain-v1 | CC-BY-4.0 | 127 GB | every Polymarket fill/split/merge/redemption 2020 to 2026-04, 1.17B fills |
| TimeSeventeen/Polymarket-v1 / -v2 | CC-BY-4.0 | 53 GB / 74 GB | on-chain logs v1 (2022-11 to 2026-04), v2 contracts (2026-04+) |
| ieshuaganocry/polymarket-onchain-trades | CC-BY-4.0 | 145 GB | 4.9B rows, 2022-11-21 to 2026-10-26 |
| paperswithbacktest/PredictionMarkets-Daily-Price / -Hourly-Price / -Daily-Markets | "other", gated (manual) | 1.1 / 2.5 / 1.9 GB | daily/hourly bars of every Polymarket token since 2022-11, point-in-time market table |
| SII-WANGZJ/Polymarket_data | none stated | 279 GB | 6.6B on-chain records |
| TrevorJS/kalshi-trades | CC-BY-4.0 | 5.7 GB | 17.46M markets, 154.5M trades, 2021-06 to 2026-01 |
| TimeSeventeen/Kalshi | none, gated | 137 GB | Kalshi L2 + trades |
| Zenodo-ML/pdata-world-...-2026-10-07 | CC-BY-4.0 | 48 MB | 450,216 resolved events / 1.75M markets across 8 venues, one schema (cross-venue matching!) |
| nikhilchandak/metaculus-binary | MIT | 3.5 MB | resolved Metaculus binaries (2025-02) |

A dataset card's licence does not override the venue's own terms (a mirror cannot relicense Kalshi data). The
paperswithbacktest daily/hourly Polymarket bars (gated, 3.6 GB) are the cheapest way to get pre-2023 and fill-based (not
forward-filled) bars. The goldsky subgraphs are dead: every Polymarket subgraph now returns `ENDPOINT_DEPRECATED` ("paused
and deprecated following Polymarket's migration to V2"). Polymarket Data API **v1 is retired**; v2 `/v2/trades` uses
`condition=`.

---

## Dataset we should build (one-off pull for the hackathon)

One script per source writes Parquet to `data/` (git-ignored, never published). Fit once, ship coefficients only.

| Table | Rows (est) | Size | Pull time | How |
|---|---|---|---|---|
| `pm_markets` (id, condition_id, token_yes, question, description, event_id, neg_risk, created, end, closed_time, volume, outcome_prices, label, class) | 274k (pre-2026) + filtered 2026 | ~60 MB | **~2 h for the full 6.3M-market walk**; ~6 min for pre-2026 only (measured 342 s) | keyset walk, `closed=true`. For 2026, keep only class=other and volume >= $1k |
| `pm_daily` (token, date, p) | ~113k markets x ~100 d = ~11M | ~80 MB | 113k calls at ~15/s = ~2 h | `prices-history?interval=max&fidelity=1440`, created >= 2023, "other", volume >= $10k |
| `pm_hourly` (token, ts, p) | 8k long-lived x 2.5k = ~20M | ~150 MB | 8k x ~8 chunks = 64k calls = ~1.2 h | 14-day windows, `fidelity=60` |
| `kalshi_markets` (**only with Kalshi's written consent**; ticker, event, series, category, open, close, settle_ts, result, strike fields, rules) | ~150k (non-sports, non-crypto-15m categories) | ~40 MB | ~20 min | `/historical/markets` + `/markets?status=settled` by `series_ticker` for Economics, Politics, Elections, Financials, Climate, Mentions, Companies, World |
| `kalshi_daily` (ticker, end_ts, bid/ask OHLC, price close, volume, OI) | ~150k x ~30 = 4.5M | ~60 MB | ~150k calls at ~10/s = ~4 h; run macro series first (~3k markets, 5 min) | historical candlesticks endpoint for pre-cutoff markets, series endpoint after |
| `mf_markets` + `mf_daily` | 60k markets, ~3M bets -> 2M daily rows | ~50 MB | markets 3 min (done); bets ~60k calls at 500/min = ~2 h | `/v0/bets`, YES/NO, >= 10 traders, drop redemptions |
| `px_daily` (symbol, exch_date, o,h,l,c, adjclose, volume, currency) | ~500 symbols x ~6k = 3M | ~50 MB | Yahoo ~5 min; Alpha Vantage 25 symbols/day on the free key | equities: Yahoo (`period1/period2`, licence unclear) or Alpha Vantage (licence-cleaner, slow); crypto: Binance Vision bulk zips (CC BY-NC-SA) |
| `px_actions` (symbol, date, dividend, split ratio) | ~30k | <1 MB | same calls | Yahoo `events` |
| `macro_daily` (series, date, value, release_ts) | ~30 series | ~5 MB | ~10 min | BLS API (CPI, NFP, U3), Fed H.15 / FOMC pages, Treasury par-yield CSV, BEA GDP (public domain); **not FRED/ALFRED (ToS bans training)** |
| `events` (type, ts_utc, source) | FOMC ~200, CPI/NFP/GDP ~1k | tiny | minutes | Fed pages, BLS API, BLS/BEA schedules (public domain) |
| `xvenue_map` (pm_id, mf_id, kalshi_ticker for display only, method, score) | ~5-20k pairs | tiny | offline | embedding match; pdata.world (CC-BY card) as an evaluation check |

Total: **~0.5 GB of Parquet, about 6-10 hours of wall-clock polite fetching**, parallel across venues. For the hackathon,
cut that to ~1 h by taking 2023-2025 Polymarket "other" >= $10k (35k markets, daily only), the Manifold markets table (already fetched) plus 10k bet series, and 500 tickers.

**Point-in-time rules.** (1) For every market-day keep only fields known that day: price, time-to-close from the original
`end`, and days since open. Never use final `volumeNum`, tags or edited descriptions as features. (2) Labels come from
final `outcomePrices` / `result` and are joined only for training. (3) Drop 50-50, "0,0" and CANCEL as labels, and keep
them as a separate "void" class for the void-risk model. (4) Join asset returns on the **exchange-local date**, with the
market probability sampled at the close of that session (16:00 New York = 21:00/20:00 UTC) from the hourly series, not
from the UTC-midnight daily point. (5) Macro values must be as first released: use the BLS/BEA first-release values with their release timestamps, not today's revised series (ALFRED would do this but its ToS bans training). (6) Split the
data into train/validation/test by resolution date, not at random (events cluster: one election produces hundreds of
correlated markets). Group by `event_id`.

---

## Data quality risks and mitigations

| Risk | Seen where | Mitigation |
|---|---|---|
| No pre-2023 Polymarket prices | 0/91 markets 2020-22 | start in 2023, or use on-chain bars (paperswithbacktest/moose-code) |
| Forward-filled odds (stale) | PM hourly flat runs median 144 h | odds volatility from changed points/trades only; add a "time since last change" feature |
| Hourly window limit | PM `startTs/endTs` > 14 d -> 400 | 14-day chunks |
| Sparse event-time series | Manifold 23% day coverage, Kalshi skips no-activity days | forward-fill with an age feature; weight by traders/volume |
| Wide-spread "prices" | Kalshi bid 0 / ask 1 on illiquid days | use the mid only if spread < 0.2; else mark as missing |
| Volume dominated by sports/crypto ladders | 95% of PM 2026 markets, Kalshi crypto/commodities | class filter + per-class calibration; cap markets per event |
| Correlated markets within events | neg-risk groups, ladders (Kalshi KXINX 20 strikes/day) | group k-fold by event; weight 1/n per event |
| Voids/partial resolutions | PM 0.22% 50-50; MF 8.1% CANCEL + 2.1% MKT | separate void model; exclude from calibration |
| Edited metadata after close | 6.7% of PM `updatedAt` > 30 d after close | features only from price/time; text features flagged as "as-of-fetch" |
| Survivorship and ticker recycling | SIVB/FRC/TWTR/ATVI 404; BBBY and FB now other instruments | key by (ticker, first_date, type); reject mismatches; Tiingo for delisted if needed |
| Yahoo silent downsampling | `range=max` -> monthly | always `period1/period2`; assert median bar spacing = 1 day |
| European OHLC inconsistencies | VUSA.L/SAP.DE ~2% of rows close outside [low, high] | use close/adjclose only |
| Holiday null rows | ^VIX 331, ^TNX 102, FRED blanks | drop nulls; never forward-fill into returns |
| Timezone/date bucketing | US 13:30/14:30 UTC, EU 07-08 UTC, crypto 00 UTC, PM/Kalshi unix UTC | convert to exchange-local date; for 24/7 crypto use the 21:00 UTC close to align with NY |
| Today's partial bar | BTC 6.5% deviation on the current day | drop the bar for the current day |
| Unofficial endpoints may break | Yahoo, PM Gamma (v1 data API already retired, subgraphs dead) | one-off pull, keep the Parquet locally; fail loudly on schema change |
| Cross-venue duplicates | same Fed/CPI/election events on PM, Kalshi, Manifold | `xvenue_map`; count an event once in calibration stats, or analyse venues separately |
| Play-money incentives | Manifold | separate calibration curve; never pooled with real-money venues |

---

## Licences (train / publish fitted coefficients), open-source non-commercial use

This is the provider's own text, fetched on 2026-12-06 by a parallel agent (verbatim quotes, < 50 words each). It is not
legal advice. Scope (user): we never redistribute raw data; the question is (1) may we **train**, (2) may we **publish
fitted coefficients/weights** in the public repo.

| Source | Train | Publish weights | The clause that decides it (verbatim) | Source page |
|---|---|---|---|---|
| **Polymarket** | **yes** | **yes** | **Informal permission from a Polymarket developer on Discord (2026-12-06): non-commercial ML training is fine. Keep a screenshot/link of that message as the record.** ToS: the data ban applies "if you are (i) a non-retail, professional entity … financial technology companies … or (ii) a market data distributor"; no scraping of the *Site* ("data mining tools, robots, crawlers…") | polymarket.com/tos (eff. 2026-08-11) |
| **Kalshi** | **no** | **no** | "Non-commercial use does not include the use of Kalshi Data without prior written consent … training a machine learning or artificial intelligence system"; no developing "services (including … portfolio management services, pre- and post-trade risk management services…) or any other derivative works without the express written consent"; Developer Agreement: "Use of Kalshi APIs is expressly limited to facilitating a members own trading on the Exchange" | kalshi-data-terms-of-service.pdf; Kalshi-Developer-Agreement.pdf |
| **Manifold** | **yes** | **yes** (not for commercial services) | "You may not use data obtained from the Site or through our API to train … models for commercial purposes without first obtaining a data license… Academic research, personal projects, and non-commercial use are permitted." Access only via the public API within rate limits | docs.manifold.markets/terms (2026-01-31) |
| **Metaculus** | **no** | **no** | "You may not use the Service, any Metaculus Content, or any User Content … to train or otherwise create or develop any artificial intelligence or machine learning model or algorithm without Metaculus's prior written permission." (they invite research requests via a form) | terms page source in github.com/Metaculus/metaculus; openapi.yml |
| **PredictIt** | likely | likely, with attribution | "This data is for non-commercial use and PredictIt shall be attributed as the source." (2024 archive copy; live page needs login) | PredictIt API FAQ (archive.org) |
| **Yahoo Finance** | **unclear, leaning no** | unclear | No "access or collect data … using any automated means … robots, spiders, scrapers … for any purpose without our express, prior permission"; yfinance README: "intended for personal use only" | Yahoo ToS; ranaroussi/yfinance |
| Stooq | likely | unclear | "The Index data may be used only for your own personal, non-commercial purposes." (archive copy; site behind a JS wall) | stooq.com/terms.html |
| Tiingo | **no** (free plan) | **no** | "You shall not use Tiingo Data … to create, train, fine-tune … any artificial intelligence or machine learning model"; "Predictive Model" includes "(including regression…)" | app.tiingo.com/tos (2026-12-03) |
| Alpha Vantage | likely | likely | licence "for personal, non-commercial use, unless you and Alpha Vantage have agreed otherwise in writing"; no ML clause | alphavantage.co/terms_of_service |
| CoinGecko | unclear | unclear | not allowed to "duplicate, reproduce, copy, store, derive from or translate any Data"; requires "Powered by Coingecko" attribution | coingecko.com/en/api_terms |
| **Binance Vision (bulk)** | **yes** | **yes, CC BY-NC-SA 4.0** | "Datasets are provided to you under the Creative Commons Attribution-NonCommercial-ShareAlike 4.0"; allows "non-commercial open-source data science evaluations". Publish derived weights under BY-NC-SA with attribution. The REST API terms were not checked, so use the bulk zips | data.binance.vision terms PDF v1.0 |
| Coinbase | **no** | **no** | "Use any Market Data to … develop, train, fine-tune, teach, validate, benchmark … any artificial intelligence or machine learning model, algorithm … whether generative or non-generative" | coinbase.com/legal/market_data (2026-08-07) |
| **FRED / ALFRED** | **no** | **no** | "All use of FRED data—including non-commercial, educational, and personal use—is subject to the following prohibitions." … "development or training of any software program or system or machine learning" | fred.stlouisfed.org/legal |
| Cboe (VIX CSV) | unclear | unclear, leaning no | "personal non-commercial use"; may not "store … create a derivative work" | cboe.com/terms |
| **Federal Reserve, BLS** (and other US agencies) | **yes** | **yes** (cite) | Fed: "in the public domain and may be copied and distributed without permission. Please cite to the Board"; BLS: "everything that we publish … is in the public domain" | federalreserve.gov/disclaimer.htm; bls.gov copyright |
| Dune / Goldsky / on-chain | likely | likely | no ML clause; Dune bans bots/scrapers outside its API | dune.com/terms; Goldsky agreement |
| HF mirrors (CC-BY cards) | follows the venue | follows the venue | a mirror cannot relicense venue data: a CC-BY Kalshi mirror is still Kalshi data | - |

**What this changes in the plan:**
- **Calibration and odds-dynamics training sets:** Polymarket (primary, 2023+) and Manifold (secondary, play money).
  PredictIt is a small optional add-on with attribution.
- **Kalshi and Metaculus may not be used for training** without written consent. Kalshi can still be *displayed* live in
  the app, as the app does today. We may ask Kalshi and Metaculus for written research permission (Metaculus explicitly
  invites requests). Until then, keep Kalshi only as a held-out sanity check, or not at all.
- **Macro and event data:** take series from the public-domain primary sources, not FRED/ALFRED. That means the BLS API
  (CPI, payrolls, unemployment), Fed H.15 / FOMC pages (policy rate, decisions), Treasury
  (`home.treasury.gov` daily par yield curve) and BEA (GDP). Point-in-time vintages must then be reconstructed from
  release dates, since ALFRED is FRED.
- **Crypto prices:** use Binance Vision bulk zips (CC BY-NC-SA). The published weights then inherit NC-SA and need
  attribution. Do not use Coinbase; CoinGecko is unclear.
- **Equity/ETF prices: no clean free source was verified.** Yahoo is unclear and leans no (automated access is banned),
  Tiingo forbids even regressions, and Alpha Vantage is "personal, non-commercial" with no ML ban (the most permissive
  we found, but it needs a free key and the free tier is rate-limited). Stooq is personal non-commercial but sits behind a
  JS wall. The cleanest option for the hackathon: fit risk models on Alpha Vantage data (free key) or treat Yahoo-fitted
  coefficients as a documented risk. Let the user decide.
- **VIX:** Cboe is unclear. Compute a realised-volatility regime from index ETF prices instead, or accept the risk with
  citation.

---

## API keys needed from the user

None is required for the one-off pull. Polymarket, Manifold, Yahoo, Binance Vision, the Fed pages and BLS API v1 all
worked keyless today.

| Key | Unlocks | Free tier enough? | Essential? |
|---|---|---|---|
| **Alpha Vantage free key** | daily equity/ETF history under "personal, non-commercial" terms with no ML clause (the licence-cleaner alternative to Yahoo) | 25 requests/day [docs], so ~25 symbols/day; whether `outputsize=full` is free on non-demo keys is not verified | **recommended** if the user does not accept the Yahoo licence risk |
| BLS API v2 key (free registration) | 500 queries/day, 20 years per query (v1: 25/day, 10 years) | yes | nice-to-have for macro series and release values |
| Metaculus token + "Unrestricted" tier + written training permission | resolutions and forecast histories | the default token is **not** enough (null fields) | no: the ToS bans training without permission |
| Kalshi API key | higher rate limits | n/a | **no**: reads are keyless, and the problem is the ToS (written consent needed for training), not access |
| FRED API key | release dates, JSON | yes | **no**: the FRED ToS bans ML/training use even for non-commercial projects |
| CoinGecko Demo key, Tiingo, Coinbase | - | - | **no**: unclear terms or an explicit training ban |
