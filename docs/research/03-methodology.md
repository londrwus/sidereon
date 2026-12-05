# 03: Methodology: from prediction-market prices to portfolio risk, hedges and belief trades

Research date: 2026-12-04. Sources were fetched live (WebSearch / WebFetch). Numbers are tagged by source type:
**[paper]** = peer-reviewed or official working paper, **[preprint]** = arXiv/SSRN not yet peer-reviewed,
**[blog]** = an independent analysis with public methods, **[unverified]** = a secondary or commercial page I could not
check against the primary source. **[estimate]** = our own back-of-envelope number, not measured.

---

## TL;DR (the recommended approach in one page)

1. **Treat a price as evidence, not truth.** Take the order-book mid (not the last trade), normalise multi-outcome
   events, apply a mild log-odds recalibration that grows with time to resolution (prices run slightly too close to 50%,
   which is the favourite-longshot pattern), and attach a confidence score from spread, depth and *prior-week* volume.
   Carry that uncertainty into the simulation as a Beta distribution. Never claim the market is wrong.
2. **Matching = three retrievers fused by rank.** BM25 on market text, a curated **factor graph** (about 30 factors:
   Fed, CPI, recession, elections, tariffs, oil, BTC ETF flows, stablecoin law, exchange hacks...) and, when available,
   embeddings (local `bge-small` via fastembed needs no key; OpenAI/Voyage with a key). Fuse with Reciprocal Rank Fusion
   (k = 60), then re-rank with an LLM when a key exists. Every link is explained ("Fed cut -> rates -> TLT duration").
3. **Impact = Delta, the YES-minus-NO return gap.** If the market says p, then on resolution the holding moves
   `(1-p)*Delta` on YES and `-p*Delta` on NO. (p = 0.2 and Delta = -10% give exactly "if YES -8%, if NO +2%".) Delta comes
   from a precision-weighted blend of (a) factor betas x factor shock, (b) historical analogue event studies, (c)
   regressing the asset on changes in the market's own probability (Snowberg/Wolfers/Zitzewitz) and (d) an LLM
   estimate, shrunk and clamped.
4. **Simulation = Ledoit-Wolf diffusion + centred event jumps.** Correlated Bernoulli (Gaussian copula) or categorical
   outcomes; events resolving after the horizon move through a Beta "probability drift". 100k paths at about 13 weekly
   steps is enough for VaR/CVaR at 95% and an interactive UI. Report VaR, CVaR, P(loss > X%), P(drawdown > X%), the top
   scenarios and each event's share of the tail.
5. **Allocation = small, explainable tweaks.** Mean-CVaR LP (Rockafellar-Uryasev) with a turnover cap, plus a hedge
   card per event: **buy `h = V*|Delta|` YES (or NO) shares**, which locks the position at today's expected value for the
   cost of spread and fees. Speculative (belief) trades use quarter-Kelly with hard caps.
6. **Belief -> markets:** parse the thesis into a proposition, polarity, horizon and conviction. Show the market-implied
   probability next to the user's, the EV per $1, the break-even probability and what the belief implies for holdings
   (`(p_user - p_mkt) * Delta`).
7. **Engine:** a NumPy reference implementation first, then a Rust core (rayon + rand_xoshiro + faer/nalgebra) shipped as
   a **PyO3/maturin extension inside the FastAPI process**. Measured Rust/NumPy MC speedups in public repos are about
   4-5x, not 100x. Use a separate axum service only if compute needs to scale on its own.

---

## 1. How accurate are prediction-market prices, and how should we adjust them?

### 1.1 Evidence

**Theory.** Wolfers & Zitzewitz show that under broad conditions prices sit close to traders' *mean* belief. The
price-to-belief mapping is always monotonic, and divergence grows with risk aversion, so extreme prices are somewhat
less informative [paper: Wolfers & Zitzewitz 2006, NBER w12200]. Prices are "useful (albeit sometimes biased)"
probability estimates.

**Polymarket, large samples.**
- Korolevalab (about 2.96M resolved markets 2024-10/2026, event-clustered bootstrap): one week before close the Brier
  score is **0.079** against 0.186 for a base-rate forecaster, with a mean calibration gap of **1.8 pp**. Brier skill
  is 48% at one month, 70% at one week and 82% at one day. For markets open 60+ days, Brier falls from 0.084 (60 days
  out) to 0.033 (7 days) to 0.021 (half a day) [blog].
- carol-747/polymarket-calibration (2,975 markets with at least $50k volume): ECE is **1.1 pp** at 7 days. On
  *contested* markets (priced 10-90%) Brier skill drops to **0.29** and ECE rises to **3.9 pp**. The recalibration slope
  is `logit P(YES) = a + b*logit(price)` with **b = 1.12 [1.02, 1.26]** at 7 days and 1.26 at 1 day [blog].
- Le (2026), 353M trades across 429k Kalshi + Polymarket contracts: "persistent underconfidence in political markets,
  where prices compress toward 50%". Calibration depends on "what, when and how much is traded" [preprint, arXiv
  2602.19520]. A summary of the same work reports an average slope of **1.32 for events more than a month away** and
  near-perfect calibration for events within one hour [unverified: secondary summary].
- Favourite-longshot bias in trade flows (588M trades): buys under 10c lose **19.3c per $1**, buys at 90c+ earn 0.83c.
  The size of the bias depends heavily on how contracts are grouped (-6.3c equal-weighted, +4.1c grouped by parent
  event). The bias holds in Crypto and Politics but not Sports [preprint: Cardozo & Rivero-Wildemauwe, arXiv 2609.12878].

**Kalshi.**
- Bürgi, Deng & Whelan (300k+ contracts): prices "improve in accuracy as markets approach closing" but show a clear
  favourite-longshot bias. **Contracts at 10c or less lose over 60%** of the money put in, contracts above 50c earn
  small positive returns and contracts above 70c earn significant positive returns after fees. The bias appears in
  **every volume quintile** (the lowest quintile has the largest bias), with no evidence that higher-volume markets
  are more efficient, and it is weakening in 2025 data. Fee = `0.07 * p * (1-p)` per contract
  [paper: CEPR DP20631 / MPRA 126350].
- Macro markets: the Kalshi median/mode had a **perfect record the day before each FOMC meeting since 2022**, a
  significant improvement over fed funds futures, although much of the edge comes from Sept 2024
  [paper: Diercks, Katz & Wright, FEDS 2026]. Krause finds the favourite-longshot bias in Kalshi CPI and unemployment
  markets [preprint: SSRN 7093759, 7110758].

**Time to resolution.** Page & Clemen (Intrade): calibration is good near expiry, but long-dated markets are biased in
the favourite-longshot direction [paper: Economic Journal 2013]. A secondary source puts the bias at **4.7-10.9 pp for
markets more than 100 days out** [unverified]. A likely mechanism is capital lock-up: a 95c contract held for a year
competes with T-bills (Korolevalab shows 1-month 90-98c favourites earning about 24% annualised) [blog].

**Elections / cross-venue.** In 2024 the venues disagreed systematically for long stretches (Ng et al. 2026, cited in
arXiv 2604.24147). A Vanderbilt study (Clinton & Huang) found PredictIt, the venue with the *lowest* volume, beat Kalshi
and Polymarket across about 2,500 political contracts [preprint/unverified figures: 93% / 78% / 67%]. On the national
race, mean daily Brier was 0.166 (Polymarket) to 0.185 (Kalshi), better than poll models [preprint: arXiv 2610.28277].

**Liquidity: the "volume trap".** Grouping markets by *total* volume makes cheap contracts look under-priced (win/price
ratio rises from 0.49 to 2.14), because volume floods in *after* the outcome becomes obvious. Grouped by *prior-week*
volume, the effect disappears (0.72-0.96) [blog: Korolevalab]. **So use only volume observed before the forecast time
as a quality signal.**

**Spread.** At 2-5c, buying at the ask instead of the mid costs about 66% of the price; at 40-95c it costs about 2%
[blog: Korolevalab]. For longshots, quoted prices are mostly spread.

**Does recalibration help out of sample?** Barely, on Brier. Fitting the slope on early markets and scoring later ones
changes Brier by -0.0001 [CI -0.0009, +0.0008] (Korolevalab), and the carol-747 repo finds it slightly *worse*. The
bias is real but small in Brier terms. It matters most in the tails, which is exactly where portfolio-relevant events
(recession, hack, ban) are often priced.

**What this means for us.**
- `b > 1` in `logit q = a + b*logit p` means that true probabilities are *more extreme* than prices: longshots are
  overpriced and favourites underpriced. The Kalshi FLB, Page-Clemen and Le's "compression toward 50%" all point the
  same way.
- The effect is small for markets resolving within a week, larger for long-dated, political and thin markets.
- Because the out-of-sample gain is close to zero, the correction should be **mild, shrunk toward b = 1, and shown to
  the user as a toggle** ("raw market" vs "adjusted").

### 1.2 Adjustment pipeline

```
raw quotes  ->  (1) clean price  ->  (2) normalise outcomes  ->  (3) recalibrate  ->  (4) confidence / Beta
            ->  (5) cross-venue pool  ->  q_adj, kappa, quality flags
```

**(1) Clean price.**
- Polymarket: `p_mid = (best_bid + best_ask)/2` from `clob.polymarket.com/book` or `/midpoint`.
- Kalshi: the book lists bids only, so `ask_yes = 1 - best_no_bid`.
- If `spread > 0.10` or the book is empty, fall back to the last trade price and flag `thin`.
- A better point estimate is the size-weighted microprice `(bid*ask_size + ask*bid_size)/(bid_size+ask_size)`.

**(2) Normalise mutually exclusive outcomes** (Fed: hold / -25 / -50; election winners). YES mids usually sum to more
than 1 (overround). Use `p_i <- p_i / sum_j p_j`. This simple proportional method is fine for the MVP. Shin's method
corrects longshots more but needs fitting.

**(3) Horizon-aware recalibration** (log-odds, shrunk):

```
logit(q) = b(h, cat) * logit(p)              # a = 0: no directional intercept
b(h)     = 1 + beta_h,  beta_h = 0.00 (h <= 7 d), 0.08 (7-30 d), 0.15 (30-180 d), 0.25 (> 180 d)   [prior, from 1.08-1.32 range]
         + 0.05 if category == politics                                                        [Le 2026]
clip p to [0.005, 0.995] before logit
```

These are *priors*. Later we refit `b` on our own archive of resolved markets, with a time-split check, and keep a fit
only if it improves out-of-sample log loss (section 7). Never fit per-market.

**(4) Confidence -> second-order uncertainty.** Model the true probability as `P ~ Beta(q*kappa, (1-q)*kappa)`.

```
kappa = clip( kappa0 * liq_factor * spread_factor * horizon_factor , 4, 400 )
  liq_factor     = log10(1 + vol_prior_7d_usd / 1000)            # prior-week volume only (volume trap)
  spread_factor  = 1 / (1 + (spread / 0.02)^2)
  horizon_factor = 1 / (1 + days_to_resolution / 90)
  kappa0 = 100
confidence badge: kappa >= 150 "high", 40-150 "medium", < 40 "low"
```

The Beta's standard deviation is `sqrt(q(1-q)/(kappa+1))`. At q = 0.3 that is ±2.3 pp for kappa = 400 and ±15 pp for
kappa = 8. Also enforce a floor: sd >= half-spread.

**(5) Cross-venue pooling** (the same event on Polymarket, Kalshi and Kalshi-on-Solana via DFlow): average in log-odds,
weighted by precision:

```
w_i = kappa_i ;  logit(q_pool) = sum w_i*logit(q_i) / sum w_i ;  kappa_pool = min(sum kappa_i, 1.5*max kappa_i)
```

The cap stops us treating correlated venues as independent evidence. Show disagreement greater than 5 pp to the user;
it is information in itself.

**Quality flags** (shown, and used to drop markets from the simulation): prior-week volume < $1k; spread > 10c;
ambiguous resolution text (LLM or keyword check for "at the discretion", "subject to"); resolution date more than 2
years out; top-holder concentration (if available).

---

## 2. Market-to-asset relevance matching

### 2.1 Data model

```
Market   {id, venue, event_id, question, description, rules, outcomes[], close_ts, resolution_ts,
          q_adj, kappa, vol_7d, spread, tags[] (venue), entities[], factors[{factor, polarity, conf}]}
Holding  {ticker, name, aliases[], asset_class, sector (GICS), industry, country, revenue_geo{},
          etf_top_holdings[], etf_sector_weights{}, crypto{chain, category}, factor_betas{}}
```

Sources: Polymarket Gamma `GET /events`, `/markets` (no key); Kalshi `external-api.kalshi.com/trade-api/v2`
`/events`, `/markets`, `/markets/{t}/orderbook` (no key for market data); Solana: tokenized Kalshi markets via the DFlow
Prediction Markets API / Jupiter (live since Dec 2025, 100% of Kalshi markets claimed). Refresh the market list every
5-15 min and quotes every 30-60 s. Cache on disk.

### 2.2 Entity extraction (no key needed)

- **Tickers and names:** an alias dictionary built from the holdings universe (ticker, legal name, short name,
  products, CEO: "NVDA | Nvidia | Jensen Huang | Blackwell | H20"). Use Aho-Corasick (`pyahocorasick`) for fast
  multi-pattern matching, plus a `$TICKER` / uppercase-token regex checked against a list of known tickers.
- **Countries / regions:** a gazetteer with demonyms ("China", "Chinese", "PRC", "Beijing").
- **Macro quantities:** regexes for `\d+\s?bps?`, `rate (cut|hike)`, `CPI`, `GDP`, `unemployment`, `\$\d+k? (BTC|ETH)`.
- **Crypto:** a chain/protocol list (Solana, Ethereum, Coinbase, Binance, Tether, Circle, USDC).
- **Optional:** spaCy `en_core_web_sm` NER for ORG/GPE/PERSON (CPU, no key).

### 2.3 Factor taxonomy (curated, versioned YAML)

Each factor has: keywords/regex for detecting it in markets, a market polarity (YES = factor up or down), and
**sensitivity priors** to sectors and assets: sign, a magnitude bucket and a mechanism text.

| Group | Factor id | Market examples | Main exposures (sign on "factor up") |
|---|---|---|---|
| Rates | `US_POLICY_RATE` | FOMC cut/hike, # cuts in 2027 | long bonds -, growth/tech -, REITs -, banks +/mixed, USD +, BTC - |
| | `US_10Y_YIELD` | 10y above X% | same as above, duration-scaled |
| Inflation | `US_CPI` | CPI > X% YoY | bonds -, TIPS +, gold +, consumer disc. -, energy + |
| Growth | `US_RECESSION` | NBER recession, GDP < 0, unemployment > X% | cyclicals -, small caps -, HY credit -, Treasuries +, staples/utilities rel. +, oil - |
| Politics | `US_ELECTION_PARTY`, `CONGRESS_CONTROL` | who wins presidency/house | sector-specific (energy, healthcare, defence, clean energy); 2004: GOP win -> equities, yields, oil, USD up [SWZ 2007] |
| Trade | `US_TARIFFS_CHINA`, `US_TARIFFS_GLOBAL`, `EXPORT_CONTROLS_CHIPS` | tariff rate on X by date | importers/retail -, semis (China revenue) -, autos -, industrials -; domestic producers + |
| Fiscal | `GOVT_SHUTDOWN`, `DEBT_CEILING` | shutdown by date | T-bills (maturity-specific) -, defence contractors -, broad equity mild - |
| Regulation | `ANTITRUST_<FIRM>`, `DRUG_PRICING`, `AI_REGULATION` | DOJ breakup, ruling by date | named firm --, peers mixed |
| Energy | `OIL_PRICE`, `OPEC_CUT`, `MIDEAST_CONFLICT` | WTI > $X, strike on Iran | energy +, airlines -, transports -, broad equity -; Iraq 2003: war -> oil +$10/bbl, S&P -15% [LWZ 2003] |
| Geopolitics | `CHINA_TAIWAN`, `RUSSIA_UKRAINE_CEASEFIRE` | invasion / ceasefire by date | TSMC/semis ---, defence +, EU equities +/- |
| Crypto | `BTC_PRICE`, `CRYPTO_ETF_APPROVAL` (SOL/XRP/...), `STABLECOIN_LAW`, `CRYPTO_MARKET_STRUCTURE_LAW`, `EXCHANGE_HACK`, `SEC_ACTION_CRYPTO`, `STRATEGIC_BTC_RESERVE` | SOL ETF by date; GENIUS-style bill; hack > $100M | named coin +/-, COIN/HOOD/MSTR/miners (beta to BTC), stablecoin issuers |
| Company | `EARNINGS_BEAT_<T>`, `PRODUCT_LAUNCH_<T>`, `CEO_CHANGE_<T>` | "Will NVDA beat...", "Tesla robotaxi by..." | the named ticker; ETF holders by weight |
| Market | `SPX_LEVEL`, `VIX_SPIKE` | S&P > X by date | all equities via beta |

**Asset-to-factor links** come from three sources, in order of trust:
1. **Estimated betas** (section 3.3) of the asset on factor proxies (TLT/^TNX, USO, UUP, GLD, BTC-USD, HYG-IEF, SPY,
   KWEB/FXI).
2. **Curated sector priors** from the table above.
3. **ETF look-through:** an ETF inherits the sector-weighted exposures and the top-holdings entity links (QQQ ->
   NVDA 8%...).

### 2.4 Retrieval and scoring

Three candidate generators, each returning a ranked list of markets per holding (and per belief, section 6):

1. **BM25** over `question + description + event title + venue tags`. The query is
   `holding name + aliases + sector + top factor keywords`. Libraries: `bm25s` or `rank_bm25` (Python), `tantivy`
   (Rust). BEIR showed BM25 is a "robust baseline" zero-shot. Dense retrievers beat it only in-domain and sometimes
   collapse under domain shift [paper: Thakur et al., NeurIPS 2021]. That is why it is the backbone without a key.
2. **Factor-graph paths:** market -> factor (detected) -> asset (beta / prior). Score =
   `match_conf * |sensitivity_prior| * exposure_weight`. This catches links with no shared words ("Fed cuts in
   March" <-> "my Zillow stock").
3. **Dense embeddings** (optional):
   - *No key:* fastembed with `BAAI/bge-small-en-v1.5` (384-d, ONNX on CPU, about 350 texts/s on a Xeon, about 10
     NDCG points better than MiniLM on BEIR [unverified: vendor/blog numbers]). Embedding about 20k markets takes about
     1 min, once.
   - *With a key:* OpenAI `text-embedding-3-small` or Voyage (Anthropic's recommended embedding partner). Store vectors
     in numpy / sqlite-vec / LanceDB; brute-force cosine is fine below about 100k markets.

**Fusion: Reciprocal Rank Fusion** [paper: Cormack, Clarke & Buettcher, SIGIR 2009]:

```
RRF(m) = sum over lists L of  w_L / (60 + rank_L(m))        # k = 60, w_BM25 = w_dense = 1, w_factor = 1.5
```

RRF needs no score calibration between BM25 and cosine, and is hard to beat without per-collection tuning (Bruch et al.
2023, cited in arXiv 2609.22770).

**Re-ranking** of the top 30 per holding:
- *No key:* a local cross-encoder (`cross-encoder/ms-marco-MiniLM-L-6-v2` or `bge-reranker-base`, CPU, about 30 pairs
  in under 1 s).
- *With a key:* an LLM judge with structured output:

```json
{"relevance": 0-3, "mechanism": "export-control ban cuts NVDA China data-centre revenue (~13%)",
 "direction_if_yes": "down", "magnitude_bucket": "medium(3-10%)", "confidence": 0.7, "factor": "EXPORT_CONTROLS_CHIPS"}
```

  Use Claude Haiku-class or GPT-mini-class for cost. Batch 10 markets per call, cache by `(market_id, ticker)`.

**Final score and filters:**

```
score = 0.5*RRF_norm + 0.3*rerank_norm + 0.2*entity_exact      (entity_exact = 1 if ticker/name in question)
keep if score > tau and quality flags ok and close_ts within [now, now + horizon*2]
dedupe by event_id (keep the most liquid market; keep all outcomes of a categorical event together)
cap 8 markets per holding, 25 per portfolio (simulation readability)
```

**Evaluation (do this once, then on every change):** hand-label about 200 (holding, market) pairs as 0-3, report
nDCG@10 and Recall@20 per generator and for the fusion. Ten tickers x 20 candidates takes about an afternoon. This
also tells us whether embeddings earn their complexity.

---

## 3. Event impact estimation

### 3.1 The core identity: impact is relative to what is already priced

Let an event E have (adjusted) probability p. Let `R_Y` and `R_N` be the holding's return over the window *conditional*
on YES and NO, and define **`Delta = R_Y - R_N`** (the YES-minus-NO gap). Today's price already reflects
`E[R] = p*R_Y + (1-p)*R_N`, so the **surprise move on resolution** is:

```
move_if_YES = R_Y - E[R] = (1 - p) * Delta
move_if_NO  = R_N - E[R] = -p * Delta
check: p*(1-p)*Delta + (1-p)*(-p*Delta) = 0   (the market is fair in expectation)
```

Example: p = 0.20 and Delta = -10% give **"if YES: -8.0%, if NO: +2.0%"**.

This is the single most important modelling choice. It stops us double-counting news the market already knows: a 95%
event moves the stock very little when it happens. It also makes the UI honest: the more likely an event is, the
smaller its YES move.

Event-level standard deviation of the holding's return is `|Delta| * sqrt(p(1-p))`. That is the quantity to rank
"which events matter for me": a coin-flip event with Delta = 10% contributes 5% vol; a 5% event with the same Delta
contributes 2.2%.

### 3.2 Four estimators of Delta, then combine

**(A) Factor route: event -> factor shock -> asset return.**

```
Delta_i = sum_k beta_ik * (x_k|YES - x_k|NO)
```

- `x_k` is a factor (2y yield, oil, USD, BTC, SPY). `beta_ik` is the asset's sensitivity.
- The factor gap often comes from the markets themselves: for an FOMC categorical event, `x|cut50 - x|hold` for the
  2y yield is roughly the rate gap scaled by pass-through. A rule of thumb is about 0.5-0.8 of the policy surprise for
  the front end [estimate].
- For CPI markets, combine the strike gap with the historical yield/equity response per 0.1 pp CPI surprise (from our
  own regression on past releases).

**(B) Historical analogues: classic event study** [paper: MacKinlay 1997].

```
AR_it = R_it - (alpha_i + beta_i * R_mt)     (market model, estimation window -250..-30 d)
CAR_i(t1,t2) = sum AR_it ;  t = CAR / (sigma_AR * sqrt(L))
```

We keep a small **event library**: a YAML of past instances per factor, with dates and measured CARs by sector. Examples:
- 2 Apr 2025 tariffs. The S&P 500 fell about 4.8% and 6.0% on 3-4 Apr and rose about 9.5% on the 9 Apr pause
  [estimate from memory of index closes; verify against price data before using]. Sector reactions differed sharply,
  and Real Estate and Financials were hit hardest in one study [paper: SF Fed Economic Letter Oct 2025; preprint: Ali,
  Zafar & Aysan, SSRN 5222998].
- 10 Jan 2024 spot-BTC ETF approval. BTC rose about 6% and then fell about 15% within 48 h ("sell the news") after a
  run-up of about 10% beforehand [unverified: press]. This is a useful warning that an *anticipated* event's Delta is
  much smaller than its narrative.
- FOMC surprises, CPI surprises, election nights 2016/2020/2024.

The library gives a prior on Delta *and* on its uncertainty (the spread across instances).

**(C) Prediction-market event study: the gold standard when a market has history** [paper: Snowberg, Wolfers &
Zitzewitz, QJE 2007; Leigh, Wolfers & Zitzewitz NBER w9587; SWZ "How Prediction Markets Can Save Event Studies",
NBER w16949]. Regress asset returns on *changes in the market's probability*:

```
r_it = a + b_i * r_mt + Delta_i * dp_t + e_t          (daily or hourly, aligned timestamps, only days with |dp| > 0)
```

The coefficient on `dp` *is* Delta: a move from p = 0 to 1 moves the asset by Delta. Classic results:
- 2004 election night: Bush probability swings moved stocks about 1-1.5% [paper: SWZ 2007].
- Iraq 2003: a 10 pp rise in war probability -> oil +$1/bbl, S&P -1.5% => **Delta(S&P) about -15%** [paper: LWZ 2003].

Practical issues:
- **Attenuation:** dp is noisy, so OLS biases Delta toward 0. Correct with reverse regression bounds or by using only
  large-|dp| days.
- **Reverse causality** in markets about asset prices themselves ("BTC > $100k") makes this circular. Skip those, since
  the mapping is mechanical anyway.
- It needs enough variation in p: require `sum |dp| > 0.3` and 20+ observations.
- **Lead/lag:** stocks can react before the prediction market [paper: SWZ 2007], so include `dp_{t+1}` and `dp_{t-1}`.
- Data: Polymarket `prices-history` and Kalshi candlesticks, both public.

**(D) LLM-assisted estimate** (with a key). Give the model the market text, the holding profile (sector, revenue mix,
top holdings) and our factor-route numbers, and ask for structured output: sign, magnitude bucket
{<1%, 1-3%, 3-10%, 10-25%, >25%}, YES-vs-NO Delta point estimate, a 50% interval, mechanism and confidence. Evidence on
LLM skill:
- LLM headline scores predict next-day returns *in sign*, and only large models do this [paper: Lopez-Lira & Tang,
  arXiv 2304.07619].
- A retrieval-augmented LLM forecaster reached Brier 0.179 vs a crowd of 0.149, and blending it with the crowd improved
  the crowd slightly (0.146) [paper: Halawi et al., NeurIPS 2024].

So: **trust the LLM's sign and mechanism more than its magnitude.** Map the bucket to a log-normal prior and shrink.

**Combine** in a precision-weighted (Gaussian) way, on the log-return scale:

```
Delta_hat = sum_j (mu_j / s_j^2) / sum_j (1 / s_j^2) ;  s_hat^2 = 1 / sum_j (1/s_j^2)  * inflation(=1.5 if estimators disagree in sign)
default s_j : (C) regression SE, floor 0.3*|mu| ; (B) cross-instance sd ; (A) 0.5*|mu| ; (D) bucket half-width
sign guard: if (A) and (D) disagree in sign and (C) unavailable -> Delta_hat = 0, flag "direction unclear"
clamp |Delta_hat| <= 3 * sigma_annual_i * sqrt(window/252)  (no single event > 3 "normal" window moves unless (B) or (C) says so)
```

### 3.3 Factor betas (needed by A, by the simulation and by matching)

- Weekly log returns over 2-3 years (about 130 points), multivariate OLS of the asset on factor proxies (SPY, ^TNX
  change, USO, UUP, GLD, BTC-USD, HYG-IEF).
- **Shrink** each beta toward the sector average (Vasicek-style): `beta_shr = w*beta_ols + (1-w)*beta_sector`, with
  `w = tau^2/(tau^2 + se^2)`.
- Orthogonalise the factors on SPY first, so that "rates beta" means rates beyond the market.
- Crypto: beta to BTC for alts and crypto equities (COIN, MSTR, miners). Compute it on 24/7 data resampled to the US
  close.

### 3.4 Presentation for retail

```
Fed cuts 50bp in March?   Market 22% (Kalshi + Polymarket, high confidence)
  TLT   if YES  +3.1% (+$310)     if NO  -0.9% (-$90)     why: lower yields -> long-duration bonds rise (duration ~16y)
  NVDA  if YES  +2.0%             if NO  -0.6%            why: growth stocks sensitive to discount rates; medium confidence
  Range bars = 50% interval of Delta; badge = min(market confidence, impact confidence)
```

Always show dollars as well as percentages, and the "already priced in" explanation: "The market thinks this is 22%
likely, so most of the effect of a NO is already in today's price."

---

## 4. Portfolio simulation

### 4.1 Model

Horizon T (default 3 months), K steps (weekly, K = 13), N holdings, M events.

**Diffusion** (everything that is not a modelled event):
- `Sigma` = Ledoit-Wolf shrinkage of the sample covariance of weekly log returns (2-3 y). Use `sklearn.covariance.
  LedoitWolf` (scaled-identity target) or the constant-correlation target [paper: Ledoit & Wolf, JPM 2004]. The
  paper's footnote warns the constant-correlation target fits poorly across very different asset classes, so for
  mixed stock + crypto + bond portfolios prefer the single-factor or identity target.
- Fat tails: multivariate Student-t with nu = 5 (scale Sigma by (nu-2)/nu).
- Drift `mu`: 0 or a small equilibrium premium. **Never** use historical means (too noisy). Belief views can shift
  `mu` (section 6).
- **Avoid double-counting:** history already contains past event shocks. Reduce the diffusion variance by the modelled
  event variance:
  `sigma_diff,i^2 = max(sigma_hist,i^2 - sum_e p_e(1-p_e)Delta_ie^2 / T_years, 0.5*sigma_hist,i^2)` (scale the Sigma
  rows/cols accordingly).

**Events as jumps** [model family: Merton 1976 jump-diffusion, with jump times known (resolution date) and jump
probability given by the market instead of a Poisson intensity]:
- Binary event e: `X_e ~ Bernoulli(P_e)`, with `P_e ~ Beta(q_e*kappa_e, (1-q_e)*kappa_e)` drawn per path (the
  second-order uncertainty from section 1.2).
- Categorical event (Fed decision, election winner): one draw from Categorical(q_1..q_J). Each outcome j has
  `Delta_ij` relative to a reference outcome, centred so `sum_j q_j * move_ij = 0`.
- **Correlation between events:** Gaussian copula. Latent `Z ~ N(0, C)`, `X_e = 1{Z_e <= Phi^-1(P_e)}`. C comes from
  (i) the factor graph (same factor, same sign -> rho 0.3-0.6) [estimate], (ii) later, the correlation of daily
  `d logit p` between the two markets. A Gaussian copula with correlation rho gives a *lower* binary correlation; if we
  want to hit a target binary correlation, solve for the latent rho by bisection (the Emrich-Piedmonte method)
  [paper: Emrich & Piedmonte, Am. Stat. 1991]. Project C to the nearest PSD matrix (eigenvalue clip).
- **Events resolving after the horizon** still matter: the probability will move. A bounded martingale `p_t` with
  linear information arrival has `Var(p_T) ~ p(1-p)*(T/T_res)`, so draw `p_T ~ Beta(p*k, (1-p)*k)` with
  `k = T_res/T - 1`. When `T >= T_res`, use the Bernoulli outcome. The holding's event term is then `(p_T - p_0)*Delta`.
  This one formula covers both cases, since `X - p` is the `T = T_res` limit.
- **Impact uncertainty:** draw `Delta_ie ~ N(Delta_hat, s_hat^2)` per path (share the draw across holdings for one
  event via a common z, so that the "this event matters more than we think" error is coherent).

**Path equation** (log returns, step k of length dt; event e resolves in step k_e):

```
log S_i,k+1 - log S_i,k = (mu_i - 0.5*sigma_i^2) dt + sqrt(dt) * (L z_k)_i                    # L = chol(Sigma_diff), z ~ t_nu
                        + sum_{e : k_e == k}  Delta_ie * (X_e - P_e)                          # resolved events, centred
terminal-only add-on for e with T_res > T:   Delta_ie * (p_T,e - p_0,e)
Portfolio value V_k = sum_i n_i * S_i,k  (+ cash, + any prediction-market contracts held: payout X_e or mark p_T,e)
```

### 4.2 Outputs

| Output | Formula / method |
|---|---|
| Distribution | histogram + percentiles (5/25/50/75/95) of `V_T / V_0 - 1` |
| VaR_alpha | `-quantile_{1-alpha}(return)`, alpha = 95%, 99% |
| CVaR_alpha (expected shortfall) | `-mean(return | return <= -VaR_alpha)` |
| P(loss > X%) | `mean(return_T < -X)` |
| P(drawdown > X%) | `mean(max_k (1 - V_k / max_{j<=k} V_j) > X)` (needs steps) |
| Event attribution | tail share of event e: `E[Delta_e-term | return <= -VaR] / E[return | return <= -VaR]` (additive in log space), plus "what if event e is removed" (re-run with the same random numbers) |
| Scenario tree | for the top 6-8 events by `|Delta_port| * sqrt(p(1-p))`, enumerate up to 2^8 = 256 joint outcomes; probability under the copula = frequency in the simulation; show the 5 most likely and the 3 worst with P >= 2% |

### 4.3 How many paths

- Standard error of a quantile: `SE(VaR_alpha) ~ sqrt(alpha(1-alpha)/N) / f(VaR)`.
- With N = 100k, the 1% tail holds 1,000 samples, so CVaR99 has a relative SE of roughly 3-5% [estimate]. VaR95 has
  5,000 tail samples, which is plenty.
- Recommendation: **20k paths for live slider updates (under 50 ms), 100k for the "full report", 1M only for offline
  checks.**
- **Common random numbers:** re-use the same seeds when comparing allocation A vs B or "with/without hedge". The
  *difference* is then far more precise than either number.
- Variance reduction: antithetic `z / -z` (free, about 2x for symmetric parts), Sobol quasi-random for the diffusion
  (scrambled Sobol via `scipy.stats.qmc`; in Rust the `sobol_burley` crate).

### 4.4 Engine: Python vs Rust, and how to ship Rust

**Cost per run:** `paths x steps x (N^2 + M)` flops. With N = 30, M = 20, K = 13, P = 100k that is about 1.2e9 flops
plus RNG [estimate].

Public measurements:

| Implementation | Workload | Time | Source |
|---|---|---|---|
| NumPy (Cholesky, vectorised) | 10 assets MC VaR | 151 ms | var-mc repo [blog] |
| Rust + rayon via PyO3 | same | 31 ms (4.9x, about 9M scenarios/s) | same |
| NumPy | 10 assets, 1M paths VaR/CVaR | 130 ms | QuantRisk-RS [blog] |
| Rust + rayon (16-core) | same | 29 ms (4.5x) | same |
| Rust + rayon (M3 Max) | 1M GBM paths | 1.6 ms | fran0x/carlo [blog] |

Takeaways:
- Against well-vectorised NumPy, Rust is **about 4-5x faster, not 100x**. For small runs (< 10k paths) the fixed
  costs make them equal.
- Rust's bigger wins are **memory**: NumPy materialises `paths x steps x N` arrays (100k x 13 x 30 x 8 B = 312 MB);
  Rust streams per path. Rust also wins on **path-dependent logic** (drawdown, categorical draws, per-path Beta/
  copula), which is awkward to vectorise.

**Expected for our sizes** [estimate]:
- NumPy, chunked (10k paths per chunk): 100k x 13 x 30 in about 0.5-1.5 s.
- Rust (rayon, 8 cores, xoshiro256++, stack-allocated per-path state): about 60-200 ms.
- Terminal-only mode (K = 1, no drawdown): about 10x cheaper in both.

**Recommendation:**
1. **Write the NumPy reference first** (about 200 lines; it is the spec and the test oracle). It is fast enough for the
   hackathon demo at 20k-50k paths.
2. **Rust core as a PyO3 extension built with maturin**, called in-process from FastAPI:
   - Crates: `pyo3`, `numpy` (zero-copy arrays), `rayon`, `rand` + `rand_xoshiro` + `rand_distr`, `faer` or
     `nalgebra` (Cholesky done once in Python is also fine).
   - Release the GIL (`py.allow_threads`) and seed per chunk (`Xoshiro256PlusPlus::seed_from_u64(seed ^ chunk_id)`) so
     results are deterministic regardless of thread count.
   - Call it from FastAPI in a threadpool (`run_in_threadpool`) so the event loop stays free.
   - Test the Rust engine against NumPy *statistically* (moments, VaR within MC error), not bit-for-bit.
3. **A separate axum service** only if we need to scale compute independently, serve non-Python clients, or isolate
   crashes. It adds a network hop, JSON/Arrow serialisation and a second deployment, which is not worth it for the MVP.
   If we go there later, send inputs as Arrow/MessagePack and keep the same Rust crate behind both the PyO3 and axum
   front ends.

---

## 5. Allocation suggestions and hedges

### 5.1 Principles for retail

- Suggest **small moves** (turnover cap 10-20% of the portfolio). Explain each in one sentence, and show the
  before/after on the *same* simulated scenarios.
- Do not chase expected return. The event layer is mean-neutral by construction (centred jumps), so suggestions are
  mainly **risk reductions**. Expected-return tilts appear only when the user states a belief (section 6).
- Separate three actions in the UI: **rebalance**, **hedge with a contract**, **express a belief** (speculation, capped).

### 5.2 Event-aware mean-CVaR (Rockafellar-Uryasev LP)

Given S simulated scenario return vectors `r_s` (subsample 5k-20k paths of the full run) and current weights `w0`:

```
min_{w, a, u}   a + 1/((1-beta) S) * sum_s u_s                          # CVaR_beta of loss  L_s = -w . r_s
s.t.            u_s >= -w . r_s - a,   u_s >= 0                         (s = 1..S)
                sum_i w_i = 1,  0 <= w_i <= w_max (e.g. 0.25),  w_i = 0 for assets the user locked
                sum_i |w_i - w0_i| <= tau  (linearise with t_i >= +/-(w_i - w0_i))
                mean_s(w . r_s) >= mean_s(w0 . r_s) - eps               # do not give up more than eps expected return
```

At the optimum `a` = VaR and the objective = CVaR [paper: Rockafellar & Uryasev, J. Risk 2000; Krokhmal, Palmquist &
Uryasev]. The problem has `S + 2N + 1` variables; HiGHS (`scipy.optimize.linprog(method="highs")`) solves S = 10k,
N = 30 in well under a second [estimate]. Because the LP is sensitive to scenario noise, use common random numbers and
report only improvements larger than 2x the MC standard error of the CVaR difference.

**Risk-parity tweak** (simpler, more explainable alternative): compute each holding's contribution to CVaR,
`RC_i = w_i * E[-r_i | tail]`, from the simulation. Flag any holding with `RC_i / CVaR > 2 * w_i` ("NVDA is 15% of
your money but 38% of your bad-case loss, mostly through the export-ban event"). Suggest trimming toward
`RC_i / CVaR <= 1.5 * w_i`.

### 5.3 Hedge sizing with prediction-market contracts (derivation)

Setup: exposure with value V today. Event E with adjusted probability q and impact gap Delta (R_Y - R_N).
- Suppose YES is the bad state (Delta < 0).
- A YES share costs `c` (the **ask**, not the mid) plus fee `f` per share (Kalshi `f = 0.07 c(1-c)`, rounded up per
  order; Polymarket taker fee `r c(1-c)`, r = 0.04-0.07 by category [blog/unverified]) and pays $1 on YES.
- Buy h shares. Value after resolution, relative to today's value V:

```
YES:  V*(1 + m_Y) + h*1 - h*(c+f)        m_Y = (1-q)*Delta    (< 0)
NO :  V*(1 + m_N)       - h*(c+f)        m_N = -q*Delta       (> 0)
```

**Full hedge = equal value in both states:**

```
V*m_Y + h = V*m_N   =>   h* = V*(m_N - m_Y) = V*(-Delta) = V*|Delta|      shares
cost          = h*(c+f) = V*|Delta|*(c+f)
locked result = V*m_N - h*(c+f) = V*|Delta|*(q - c - f)   ~ -(spread/2 + fee) * V*|Delta|   when c ~ q
```

Three facts to show users:
1. **The number of shares is independent of the price.** One share's payoff differs by exactly $1 between the two
   states, so you need as many shares as the dollar gap.
2. **A fair hedge costs nothing in expectation.** Its expected cost is `h*(c + f - q)`: only the half-spread plus the
   fee (plus any longshot overpricing, section 1). It turns a lottery into the expected value.
3. "Offset the expected loss in the bad state" gives the same answer. Requiring
   `h*(1-c-f) = V*(1-q)*|Delta|` gives `h = V|Delta|(1-q)/(1-c-f)`, which equals `V|Delta|` when `c + f = q`.

If NO is the bad state (Delta > 0), buy NO shares at `c_NO ~ 1 - c_YES_bid`, with the same formula and `h* = V*Delta`.

**Portfolio aggregation:** dollar delta per event `D_e = sum_i V_i * Delta_ie`, then `h_e* = |D_e|` shares on the side
that pays in the bad state. Correlated events: hedging the largest `|D_e| * sqrt(q(1-q))` first captures most of the
benefit. Verify in the simulation by adding the contracts as instruments (payout `X_e`) and re-reading CVaR with the
same random numbers.

**Practical hedge ratio** `h = theta * |D_e|` with:
- `theta = 0.5` by default: "half hedge", because Delta is an estimate with sd `s_hat`. With an unbiased Delta
  estimate, full hedging is variance-optimal in expectation, but basis error makes users feel the over-hedge more.
  A half hedge removes about 75% of the event variance [simple algebra: residual `(1-theta)^2`].
- Budget cap: `h * (c+f) <= 1-2%` of portfolio per event and `<= 5%` total.
- Liquidity cap: `h <= depth available within 2c of the best ask`. Compute the fill price by walking the book.
- Timing mismatch: if the stock moves on *news* before resolution, the contract's mark moves too (both are functions of
  p), so the hedge still works mark-to-market. If the market resolves *after* the user's horizon, the hedge is
  mark-to-market only; show that.
- **Resolution/basis risk** card: "This contract pays if X is officially announced by date D; your stock could fall
  for related reasons that this contract does not cover."

**Worked example** [estimate, illustrative]:
- NVDA position $10,000; "US bans H-series chip exports to China by 31 Mar" at q = 0.20, ask 0.21; Delta = -10%.
- If YES: -8% (-$800). If NO: +2% (+$200).
- Full hedge: h = $10,000 x 0.10 = 1,000 YES shares. Cost = 1,000 x (0.21 + 0.07 x 0.21 x 0.79) = 1,000 x 0.2216 =
  $221.6.
- Result: YES: -800 + 1000 - 221.6 = -$21.6. NO: +200 - 221.6 = -$21.6. The position is locked at -$21.6, which is the
  spread and fee.
- Half hedge: $111 premium; YES -$411, NO +$89.

### 5.4 Kelly-style caps for belief trades

For a binary contract at all-in price `c' = c + f` with the user's (shrunk) probability `p*`:

```
YES: f_kelly = (p* - c') / (1 - c')       if p* > c'
NO : f_kelly = ((1-p*) - c'_NO) / (1 - c'_NO)
p*  = c + lambda*(p_user - c)  with lambda = 0.3 default ("market is usually right"; Brier skill about 0.5 one month out to 0.8 one day out, section 1)
stake = min( 0.25 * f_kelly * bankroll,  2% of portfolio per market,  10% of portfolio across all contracts )
```

- Fractional Kelly: betting a fraction a of Kelly keeps about `a(2-a)` of the growth rate. Quarter Kelly keeps about
  44% of the growth and greatly reduces drawdowns [paper: MacLean, Thorp & Ziemba 2010, via practitioner summaries].
- Over-betting at 2x Kelly takes growth to about zero.
- Never apply Kelly to hedges: a hedge is sized by exposure (5.3), not by edge.

---

## 6. "Belief -> markets"

### 6.1 Flow

```
user text  -> parse -> {proposition, polarity, horizon, conviction p_user, entities, factors}
           -> retrieve markets (same hybrid retriever, query = proposition + entities + factor keywords)
           -> align polarity (is the market's YES the user's belief or its negation?) -> user confirms the match
           -> compare p_user vs q_mkt, compute EV / break-even / Kelly-capped stake
           -> map to portfolio: implied tilt (p_user - q_mkt) * Delta_i per holding; optional "views" into the optimiser
```

**Parsing.**
- *With a key:* an LLM with a JSON schema (several claims per thesis are allowed).
- *Without a key:* rules.
  - Probability: explicit `(\d{1,3})\s?%` wins.
  - Otherwise words of estimative probability: "almost certain" 0.93, "very likely" 0.85, "likely/probably" 0.70,
    "maybe/could" 0.45, "unlikely" 0.25, "very unlikely" 0.10 [estimate, in the spirit of Sherman Kent's scale].
  - Negation cues (not, won't, fail, no) flip polarity.
  - Dates: `dateparser`.
- Always show the parsed claim and let the user edit the probability with a slider. Conviction is the user's, not ours.

**Polarity alignment:** compare the claim with the market question. LLM: "same / opposite / unrelated". No key: the
negation-count parity plus antonym pairs (cut/hike, above/below, win/lose, approve/reject). If unsure, ask the user.

### 6.2 What to show

```
Your belief: "The Fed cuts at least twice before July"          You: 70%
Best match:  Kalshi "Number of cuts by June 2027 >= 2"  Market: 41% (adjusted 39%, high confidence, $2.1M 7-day vol)
Gap: +31 pp  (log-odds +1.3)
If you are right, a YES share bought at 42c (incl. fee) is worth 70c on average -> EV +67% per $1.
Break-even: you need to be right more than 42% of the time.
Sized at quarter-Kelly with our "market is usually right" shrink -> suggested stake $180 (cap 2%).
Your portfolio already bets on this: TLT and growth tech gain if YES. Your belief implies +1.9% expected return for TLT
relative to the market view. Buying the contract would *add* to that exposure, not diversify it.
```

Formulas:

```
EV_YES per $1 = p_user / c'_YES - 1 ;   EV_NO per $1 = (1-p_user) / c'_NO - 1
break-even p  = c'
implied tilt for holding i:  dE[R_i] = (p_user - q_mkt) * Delta_i          (Black-Litterman-lite view)
combined probability (if the user asks "what should I believe"): logit p_comb = (1-lambda) logit q_mkt + lambda logit p_user
```

The tilt feeds the mean-CVaR LP as `mu_i += dE[R_i]` *only when the user opts in*, with the same turnover cap. This is
the one place where Sidereon changes expected returns.

**Guardrails:**
- Show the market's track record next to the gap ("one week out, markets like this cut forecast error by about 70% vs a
  base rate").
- Flag when the user's belief adds concentration to an exposure they already hold.
- Prediction-market access differs by jurisdiction: Kalshi is CFTC-regulated in the US, and Polymarket's
  international venue geoblocks US users. Show only venues the user can legally use.
- Not investment advice.

---

## 7. What we build for the hackathon MVP vs later

### MVP (hackathon)

| Area | Build | Why it is enough |
|---|---|---|
| Data | Polymarket Gamma + CLOB mids, Kalshi public `/events`, `/markets`, `/orderbook`; disk cache; yfinance for prices | all public, no keys |
| Probability | mid/microprice, multi-outcome normalisation, fixed horizon recalibration (`b` prior table) behind a toggle, kappa from prior-week volume/spread/horizon, 3-level badge | evidence says the correction is small; uncertainty matters more |
| Matching | alias dictionary + Aho-Corasick, BM25 (`bm25s`), curated factor YAML (about 30 factors, sector priors), RRF; fastembed `bge-small` if time allows; LLM re-rank if a key is set | works fully offline; explainable links |
| Impact | factor route (shrunk betas on 7 proxies) + LLM estimate if a key is set + a small hand-built event library (about 10 events); centred YES/NO display | the identity in 3.1 is the core idea, the estimators can be rough |
| Simulation | NumPy: Ledoit-Wolf (sklearn), Student-t diffusion, Gaussian-copula Bernoulli + categorical events, per-path Beta p and N(Delta); 20k-100k paths, 13 steps; VaR/CVaR/P(loss>X)/P(DD>X); top scenarios; event tail attribution | fast enough; becomes the test oracle |
| Allocation | hedge card (5.3 formula, ask + fee, depth check, half-hedge default); CVaR LP via `linprog(highs)` with a turnover cap; CVaR-contribution flags | explainable, small moves |
| Belief | LLM parse (or regex fallback), polarity confirm, gap/EV/break-even/quarter-Kelly, implied holding tilt | the full feature, minimal UI |
| Rust | optional: if one person is free, port only the path loop to a PyO3/maturin module | NumPy already meets demo latency |

### Later

1. **Recalibration fitted on our own archive** of resolved markets (Polymarket + Kalshi), by category x horizon x
   prior-week-volume cell, with time-split validation. Keep it only if out-of-sample log loss improves (it may not:
   section 1).
2. **Prediction-market event-study Deltas** (3.2 C) computed automatically for every market with history, with
   attenuation correction. Build a growing **impact library** and track realised vs predicted moves on each resolution,
   so the impact estimates get their own calibration score.
3. **Event correlations from data:** correlation of daily `d logit p` between markets -> copula matrix, and conditional
   markets where venues list them.
4. **Rust engine** (rayon, Sobol, antithetic, streaming, path-dependent drawdown) as the default; an axum service only
   if compute must scale separately.
5. **Learned re-ranker** trained on user feedback (thumbs up/down on market-holding links), cross-venue pooling with
   disagreement alerts, Solana-native execution via DFlow/Jupiter for hedges.
6. **Richer risk:** regime-switching vol, option-implied vols for the diffusion term, earnings dates as scheduled
   jumps, FX for non-USD holdings.
7. **Backtest harness:** replay historical portfolios with the markets live at that time. Measure whether hedges
   suggested by the system reduced realised drawdowns, net of spread and fees.

---

## 8. Pseudocode (end to end)

```python
def analyse(portfolio, horizon_days=90, beliefs=(), n_paths=50_000, seed=7):
    mkts = fetch_markets()                                  # Polymarket + Kalshi (+ DFlow), cached
    for m in mkts:
        m.p   = clean_price(m.book)                         # mid / microprice, Kalshi ask = 1 - no_bid
        normalise_group(m.event)                            # sum to 1 for exclusive outcomes
        m.q   = recalibrate(m.p, m.days_to_res, m.category) # logit q = b(h,cat) * logit p
        m.kappa, m.flags = confidence(m.vol_prior_7d, m.spread, m.days_to_res)
    pool_cross_venue(mkts)

    holdings = enrich(portfolio)                            # sector, aliases, ETF look-through, betas (shrunk)
    links = {}
    for h in holdings:
        cands = rrf([bm25(h), factor_paths(h), dense(h) if EMB else []], k=60)
        cands = rerank(h, cands[:30]) if LLM or CROSS_ENC else cands
        links[h] = [c for c in cands if c.score > TAU and c.ok][:8]

    events = select_events(links, max_events=25)
    for e in events:
        for h in holdings:
            e.delta[h], e.sd[h] = combine([factor_route(e, h), analogue(e, h), pm_event_study(e, h), llm_impact(e, h)])

    Sigma = ledoit_wolf(weekly_log_returns(holdings, years=3))
    Sigma = remove_event_variance(Sigma, events, horizon_days)
    C     = event_copula(events)                            # factor-graph prior, PSD-projected
    sims  = simulate(holdings, Sigma, events, C, horizon_days, steps=13, n_paths=n_paths, seed=seed)  # NumPy or Rust

    risk     = metrics(sims)                                # VaR/CVaR, P(loss>X), P(DD>X), attribution, scenarios
    hedges   = [hedge_card(e, sims) for e in top_events(events, sims)]   # h = theta*|sum_i V_i Delta_ie|
    rebal    = mean_cvar_lp(sims.subsample(10_000), w0=portfolio.weights, tau=0.15)
    beliefs_ = [belief_card(b, mkts, holdings, events) for b in beliefs]
    return Report(links, events, risk, hedges, rebal, beliefs_)
```

---

## Sources

Prediction-market accuracy and bias
- [Wolfers & Zitzewitz, "Interpreting Prediction Market Prices as Probabilities", NBER w12200](https://www.nber.org/system/files/working_papers/w12200/w12200.pdf)
- [Bürgi, Deng & Whelan, "Makers and Takers: The Economics of the Kalshi Prediction Market" (SSRN 5502658 / CEPR DP20631)](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5502658), [MPRA PDF](https://mpra.ub.uni-muenchen.de/126350/1/MPRA_paper_126350.pdf), [CEPR](https://cepr.org/publications/dp20631)
- [Cardozo & Rivero-Wildemauwe, "The Favorite-Longshot Bias in Prediction Markets: Evidence from Polymarket", arXiv 2609.12878](https://arxiv.org/abs/2609.12878)
- [Le, "Decomposing Crowd Wisdom: Domain-Specific Calibration Dynamics in Prediction Markets", arXiv 2602.19520](https://arxiv.org/abs/2602.19520)
- [Korolevalab, "How accurate is Polymarket? Calibration, longshot bias and a volume trap" (2026)](https://blog.korolevalab.com/blog/2026/polymarket-accuracy/)
- [carol-747/polymarket-calibration (GitHub)](https://github.com/carol-747/polymarket-calibration)
- [Page & Clemen, "Do Prediction Markets Produce Well-Calibrated Probability Forecasts?", Economic Journal 2013](https://onlinelibrary.wiley.com/doi/abs/10.1111/j.1468-0297.2012.02561.x)
- [arXiv 2602.21091 (interest-bearing positions / long-horizon problem)](https://arxiv.org/html/2602.21091)
- [Snowberg & Wolfers, "Explaining the Favorite-Longshot Bias", NBER w15923 / JPE 2010](https://www.nber.org/papers/w15923)
- [Diercks, Katz & Wright, "Kalshi and the Rise of Macro Markets"](https://www.jareddeankatz.com/files/Prediction_Markets_2026_04.pdf), [ECB conference version](https://www.ecb.europa.eu/press/conferences/shared/pdf/20261005_monpolconf/Wright_paper.pdf)
- [BMLL, "When Kalshi and Fed funds futures disagree"](https://www.bmlltech.com/news/market-insight/when-kalshi-and-fed-funds-futures-disagree)
- [Krause, CPI markets FLB (SSRN 7093759)](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7093759), [unemployment markets (SSRN 7110758)](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7110758)
- [Clinton & Huang, political prediction markets accuracy (OSF)](https://osf.io/download/d5yx2/)
- [arXiv 2610.28277, "Diversity, Efficiency, and Incentives in Political Prediction Markets"](https://arxiv.org/pdf/2610.28277)
- [arXiv 2604.24147, "Price as Focal Point"](https://arxiv.org/pdf/2604.24147)

Event impact
- [Snowberg, Wolfers & Zitzewitz, "Partisan Impacts on the Economy", NBER w12073 / QJE 2007](https://www.nber.org/system/files/working_papers/w12073/w12073.pdf)
- [Snowberg, Wolfers & Zitzewitz, "How Prediction Markets Can Save Event Studies", NBER w16949](https://www.nber.org/system/files/working_papers/w16949/w16949.pdf)
- [Leigh, Wolfers & Zitzewitz, "What Do Financial Markets Think of War in Iraq?", NBER w9587](https://www.nber.org/papers/w9587)
- [MacKinlay, "Event Studies in Economics and Finance", JEL 1997 (summary)](https://en.wikipedia.org/wiki/Event_study)
- [SF Fed Economic Letter, "Market Reactions to Tariff Announcements" (Oct 2025)](https://www.frbsf.org/research-and-insights/publications/economic-letter/2025/10/market-reactions-to-tariff-announcements/)
- [Ali, Zafar & Aysan, tariffs event study (SSRN 5222998)](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5222998)
- [FXStreet, BTC ETF launch reaction](https://www.fxstreet.com/cryptocurrencies/news/bitcoin-etf-launch-a-turning-point-or-a-teething-stage-202401151200)
- [Lopez-Lira & Tang, "Can ChatGPT Forecast Stock Price Movements?", arXiv 2304.07619](https://arxiv.org/abs/2304.07619v2)
- [Halawi et al., "Approaching Human-Level Forecasting with Language Models", NeurIPS 2024](https://proceedings.neurips.cc/paper_files/paper/2024/file/5a5acfd0876c940d81619c1dc60e7748-Paper-Conference.pdf)
- [Satopää et al., "Combining multiple probability predictions using a simple logit model"](https://www.researchgate.net/publication/260030454_Combining_multiple_probability_predictions_using_a_simple_logit_model)

Retrieval
- [Cormack, Clarke & Buettcher, RRF (SIGIR 2009), explained](https://bigdataboutique.com/blog/reciprocal-rank-fusion-how-it-works-and-when-to-use-it)
- [Thakur et al., BEIR (NeurIPS 2021)](https://arxiv.org/abs/2104.08663)
- [arXiv 2609.22770, dense-sparse fusion on BEIR](https://arxiv.org/pdf/2609.22770)
- [FastEmbed vs Sentence Transformers CPU speed](https://inferensys.com/differences/private-rag-vs-fully-local-ai-architectures/local-embedding-model-alternatives/fastembed-vs-sentence-transformers)
- [Self-hosted embedding benchmark](https://blog.searchlayer.tech/2025/12/14/benchmark-self-hosted-embedding-models/)

Simulation and optimisation
- [Ledoit & Wolf, "Honey, I Shrunk the Sample Covariance Matrix"](http://www.ledoit.net/honey.pdf)
- [Merton, "Option Pricing When Underlying Stock Returns are Discontinuous" (JFE 1976)](https://www.researchgate.net/publication/222451587_Option_Prices_When_Underlying_Stock_Returns_Are_Discontinuous)
- [Emrich & Piedmonte (1991), correlated binary variates](https://www.semanticscholar.org/paper/A-Method-for-Generating-High-Dimensional-Binary-Emrich-Piedmonte/298c5d9ded36547766e0439a6410f4c3ae43d7e5), [simstudy note on copula bias](https://www.r-bloggers.com/2018/09/simstudy-update-improved-correlated-binary-outcomes/)
- [Krokhmal, Palmquist & Uryasev, "Portfolio Optimization with CVaR Objective and Constraints"](https://uryasev.ams.stonybrook.edu/wp-content/uploads/2011/11/kro_CVaR.pdf)
- [Kelly sizing for prediction markets (practitioner)](https://dev.to/predictarium/how-much-to-put-on-kelly-sizing-for-prediction-markets-268b)
- [montecarlo_rust / var-mc (PyO3 vs NumPy)](https://github.com/jayhere1/montecarlo_rust), [QuantRisk-RS](https://github.com/Henix212/QuantRisk-RS), [fran0x/carlo](https://github.com/fran0x/carlo), [xenoform-rs](https://pypi.org/project/xenoform-rs/0.2.0/)

APIs / venues
- [Kalshi API: market data quick start](https://docs.kalshi.com/getting_started/quick_start_market_data), [Get Markets](https://docs.kalshi.com/api-reference/market/get-markets)
- [Polymarket API guide (Gamma, CLOB)](https://www.dwellir.com/guides/polymarket-api-guide)
- [DFlow Prediction Markets API (Kalshi on Solana)](https://solana.com/news/dflow-prediction-markets-api), [Kalshi: tokenized predictions on Solana](https://news.kalshi.com/p/kalshi-solana-tokenized-predictions)
