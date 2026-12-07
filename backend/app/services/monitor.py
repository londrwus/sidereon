"""Monitor: "what changed since yesterday, and why", in one calm line.

No stored snapshots: yesterday's inputs are rebuilt from data we already have. Each simulated event's odds 24 h ago
(the market's change_24h), each holding's value 24 h ago (portfolio-history cache, else the quote's 24 h change),
today's vols (yesterday's when an in-memory snapshot of the live vol estimates from 12-36 h ago exists). The engine
runs yesterday's state and then substitutes one input at a time (vols, each price, each event's odds) with the same
seed and paths (common random numbers), so the effects telescope exactly to the total change of the 90-day bad case
(p5) and expected value.

Proportion: materiality (app/services/materiality.py, loaded lazily) decides how loud a change is. Without it every
event counts as 'watch' with no watch level.

News: the top 1-2 odds drivers that moved >= 5 points get recent headlines (background fill, 30 min cache) and,
with an LLM, a <= 12-word "why". Source: Finnhub when FINNHUB_API_KEY is set (it has no keyword search, so its
general and crypto feeds, plus company news for the stocks the event moves, are fetched once per 10 min and matched
on the question's key words), else GDELT. Everything here is optional and failure-tolerant.
"""
from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
import math
import re
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlparse

import httpx
import orjson

from app.core.cache import cached, get_cache
from app.core.config import get_settings
from app.core.http import get_client
from app.domain.models import Market, MonitorChanges, MonitorDriver, MonitorForecast, NewsSource
from app.services.plan import bad_side, k_usd, short_event

log = logging.getLogger(__name__)

HORIZON = 90
CACHE_TTL = 600
QUIET_SHARE = 0.003  # |bad-case change| below 0.3% of the value: a quiet day
MOVED_PTS = 3.0  # an event moving at least this much counts toward the day's tier
NAMED = 3  # named drivers per kind
NAME_PTS = 0.01  # an event is named only when its odds moved at least 1 point
PRICE_WAIT = 0.5
SNAP_MIN_AGE = 12 * 3600
SNAP_MAX_AGE = 36 * 3600
NEWS_MIN_PTS = 5.0
NEWS_DRIVERS = 2
NEWS_TTL = 1800
NEWS_FAIL_TTL = 300
NEWS_TIMEOUT = 3.0
GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_GAP_S = 5.5
GDELT_BACKOFF_S = 120.0
NEWS_UA = "Mozilla/5.0 (compatible; news-reader/1.0)"
FINNHUB_URL = "https://finnhub.io/api/v1"
FINNHUB_FEEDS = ("general", "crypto")
FINNHUB_FEED_TTL = 600
FINNHUB_MAX_AGE_S = 48 * 3600
FINNHUB_STOCKS = 2  # company-news feeds per event (the stocks it moves most)
_TITLES = {"prime", "minister", "president", "governor", "senator", "mayor", "ceo", "chair", "chairman", "house",
           "senate", "congress", "election", "party", "court", "supreme", "general", "secretary"}
TIER_RANK = {"quiet": 0, "watch": 1, "act": 2}
_TAIL = {"above", "below", "over", "under", "of", "in", "by", "the", "a", "an", "at", "to", "for", "and", "or", "x"}
_STOP = {"will", "the", "and", "for", "with", "from", "before", "after", "end", "than", "more", "less", "over",
         "under", "above", "below", "between", "least", "most", "any", "this", "that", "into", "out", "new", "next",
         "who", "what", "which", "when", "how", "does", "have", "has", "been", "its", "his", "her", "their", "year",
         "month", "week", "day", "december", "january", "february", "march", "april", "june", "july", "august",
         "september", "october", "november", "dec", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "oct",
         "nov", "hit", "reach", "win", "yes"}

WHY_SYSTEM = """You explain in plain, calm English why a prediction market's odds moved in the last 24 hours, using \
only the headlines given. One line, at most 12 words, no advice, no hype. If the headlines do not explain it, say what \
they are about. Return JSON: {"why": "..."}"""


# ===================================================================== materiality (lazy, optional)


def _default_mat(tier: str = "watch") -> Any:
    return SimpleNamespace(tier=tier, loss_share=None, worst_share=None, watch_level=None, note=None)


def materiality_for(a: Any) -> dict[str, Any]:
    """market_id -> Materiality from app.services.materiality.assess; {} when the module or the call is unavailable
    (callers then treat every event as 'watch' with no watch level)."""
    try:
        from app.services import materiality as mat_mod
    except ImportError:
        return {}
    total = float(getattr(getattr(a, "portfolio", None), "total_value_usd", 0.0) or 0.0) or float(a.total)
    try:
        return dict(mat_mod.assess(a, total) or {})
    except Exception:
        log.warning("monitor: materiality unavailable", exc_info=True)
        return {}


def mat_of(mats: dict[str, Any], market_id: str) -> Any:
    """The event's Materiality; with no materiality at all every event is 'watch', otherwise a missing one is quiet."""
    if not mats:
        return _default_mat("watch")
    return mats.get(market_id) or _default_mat("quiet")


def mat_tier(m: Any) -> str:
    t = str(getattr(m, "tier", "watch") or "watch")
    return t if t in TIER_RANK else "watch"


def mat_level(m: Any) -> float | None:
    v = getattr(m, "watch_level", None)
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if 0.0 < v < 1.0 else None


# ===================================================================== small helpers


def _words(s: str, n: int) -> str:
    return " ".join(s.split()[:n])


def _pct(p: float) -> str:
    return f"{round(p * 100)}%"


def _prev_prob(m: Market) -> tuple[float, float] | None:
    """(prob_yes, prob_adj) 24 h ago, None when the market reports no 24 h change."""
    if m.change_24h is None or not math.isfinite(float(m.change_24h)) or abs(float(m.change_24h)) < 1e-9:
        return None
    d = float(m.change_24h) / 100.0
    p0 = min(max(float(m.prob_yes) - d, 0.001), 0.999)
    adj = float(m.prob_adj or m.prob_yes)
    return p0, min(max(adj - (float(m.prob_yes) - p0), 0.001), 0.999)


def _forecast(value: float, out: dict) -> MonitorForecast:
    def opt(x: Any) -> float | None:
        try:
            x = float(x)
        except (TypeError, ValueError):
            return None
        return round(x, 4) if math.isfinite(x) else None

    return MonitorForecast(value_usd=round(value, 2), expected_usd=round(float(out["expected"]), 2),
                           bad_case_usd=round(float(out["percentiles"]["p5"]), 2),
                           prob_dip_20=opt(out.get("prob_drawdown_20")), prob_recover=opt(out.get("prob_recover")))


def news_query(question: str) -> str | None:
    """'Will China invade Taiwan in 2027?' -> 'China invade Taiwan' (GDELT ANDs the words; short ones are refused)."""
    words = re.findall(r"[A-Za-z][A-Za-z0-9'&.-]+", short_event(question, 80))
    keep: list[str] = []
    for w in words:
        w = w.strip(".'-")
        if len(w) < 3 or w.lower() in _STOP or w.lower() in {k.lower() for k in keep}:
            continue
        keep.append(w)
    return " ".join(keep[:4]) if keep else None


def _stem(w: str) -> str:
    w = w.lower().strip("'")
    return (w[:-1] if len(w) > 3 and w.endswith("s") else w)[:6]


def _tokens(text: str) -> set[str]:
    return {_stem(t) for t in re.findall(r"[A-Za-z][A-Za-z0-9'&-]+", text)}


def match_articles(query: str, articles: list[dict], now: float, n: int = 5) -> list[dict]:
    """Finnhub articles about `query` (news_query words). A word counts when an article token shares its stem
    ('tariffs' ~ 'tariff'); headline hits weigh double. An article needs a headline hit, and either 2 distinct words
    or the query's only name (a capitalised word such as 'Netanyahu'); at most 48 h old; best score first, then newest."""
    words = {_stem(w) for w in query.split()}
    names = {_stem(w) for w in query.split() if w[:1].isupper() and w.lower() not in _TITLES}
    need = min(2, len(words))
    scored: list[tuple[int, int, dict]] = []
    seen: set[str] = set()
    for art in articles:
        head = str(art.get("headline") or "").strip()
        ts = int(art.get("datetime") or 0)
        if not head or now - ts > FINNHUB_MAX_AGE_S or head.lower() in seen:
            continue
        hit_h = words & _tokens(head)
        hit_b = (words & _tokens(str(art.get("summary") or ""))) - hit_h
        sole_name = len(names) == 1 and bool(hit_h & names)  # 'Netanyahu' alone is enough; 'Trump' of 'Trump, China' is not
        if not hit_h or (len(hit_h | hit_b) < need and not sole_name):
            continue
        seen.add(head.lower())
        scored.append((2 * len(hit_h) + len(hit_b), ts, {**art, "headline": head}))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    return [a for _, _, a in scored[:n]]


def _stock_symbol(a: Any, holding_id: str) -> bool:
    """A listed stock or fund (company news exists for it); not crypto, cash or a prediction position."""
    for h in getattr(a, "holdings", []) or []:
        if h.id == holding_id:
            cls = str(getattr(h.asset_class, "value", h.asset_class)).lower()
            return cls in {"equity", "stock", "etf", "fund"} and h.market_id is None
    return False


def _news_client() -> httpx.AsyncClient:
    return get_client("gdelt", timeout=NEWS_TIMEOUT)


# ===================================================================== service


class MonitorServiceImpl:
    def __init__(self, container: Any) -> None:
        self.c = container
        self._snaps: dict[str, list[tuple[float, dict]]] = {}  # portfolio key -> [(time, holding_id -> AssetRisk)]
        self._news_inflight: set[str] = set()
        self._gdelt_lock = asyncio.Lock()
        self._gdelt_last = 0.0
        self._gdelt_down_until = 0.0
        self._bg: set[asyncio.Task] = set()

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    # ------------------------------------------------------------ public
    async def changes(self, session: str) -> MonitorChanges:
        a = await self.c.risk.analysis(session, fast=True)
        if not a.holdings or a.total <= 0:
            zero = MonitorForecast(value_usd=0.0, expected_usd=0.0, bad_case_usd=0.0)
            return MonitorChanges(as_of=datetime.now(UTC), horizon_days=HORIZON, forecast=zero, yesterday=zero,
                                  drivers=[], headline="Add holdings and we will start watching them.",
                                  tier="quiet")

        async def compute() -> dict:
            return (await self._compute(session, a)).model_dump(mode="json")

        out = MonitorChanges.model_validate(await cached(f"monitor:changes:{a.key}", CACHE_TTL, compute))
        with contextlib.suppress(Exception):
            await self._attach_news(a, out)
        return out

    # ------------------------------------------------------------ yesterday's inputs
    async def _prev_values(self, session: str, holdings: list[Any]) -> dict[str, float]:
        """holding_id -> value 24 h ago: the quote's own 24 h change first (the number the holdings table shows, so the
        headline never disagrees with it), else the portfolio-history path (cache)."""
        prev: dict[str, float] = {}
        for h in holdings:
            chg = getattr(h, "change_24h_pct", None)
            if chg is not None and math.isfinite(float(chg)) and float(chg) > -99.0:
                prev[h.id] = float(h.value_usd) / (1.0 + float(chg) / 100.0)
        holdings = [h for h in holdings if h.id not in prev]
        if not holdings:
            return prev
        ph = getattr(self.c, "portfolio_history", None)
        if ph is not None:
            try:
                from app.services.portfolio_history import RANGES

                get_keys = getattr(self.c.portfolio, "price_keys", None)
                keys = await get_keys(session) if get_keys else {}
                spec = RANGES["1W"]
                now = int(time.time())

                async def one(h: Any) -> tuple[str, float | None]:
                    pts = await ph.for_holdings([h], keys, spec, now)
                    vals = [p.value_usd for p in pts]
                    if len(vals) < 2 or max(vals) - min(vals) < 1e-9:  # flat: no series (or nothing to read)
                        return h.id, None
                    then = min(pts, key=lambda p: abs(p.t - (now - 86400)))
                    return h.id, float(then.value_usd)

                task = asyncio.ensure_future(asyncio.gather(*(one(h) for h in holdings)))
                # shielded: a slow first fetch keeps filling the cache in the background
                for hid, v in await asyncio.wait_for(asyncio.shield(task), PRICE_WAIT):
                    if v is not None and v > 0:
                        prev[hid] = v
            except Exception:
                log.info("monitor: price history unavailable, using 24h quotes", exc_info=True)
        return prev

    def _snapshot_risks(self, a: Any) -> dict | None:
        """Record today's vol estimates; return the ones from 12-36 h ago closest to 24 h, if any."""
        now = time.time()
        snaps = [s for s in self._snaps.get(a.key, []) if now - s[0] <= SNAP_MAX_AGE]
        old = [s for s in snaps if now - s[0] >= SNAP_MIN_AGE]
        if a.risks and (not snaps or now - snaps[-1][0] > 3600):
            snaps.append((now, dict(a.risks)))
        self._snaps[a.key] = snaps[-40:]
        if len(self._snaps) > 500:
            self._snaps = {k: v for k, v in list(self._snaps.items())[-250:]}
        if not old:
            return None
        return min(old, key=lambda s: abs(now - s[0] - 86400))[1]

    # ------------------------------------------------------------ attribution
    async def _compute(self, session: str, a: Any) -> MonitorChanges:
        from app.services import quant
        from app.services.risk import SIM_EVENTS, SIM_PATHS, SIM_SEED

        risk = self.c.risk
        bets = list(getattr(a, "bets", []) or [])
        # held prediction shares move with their own market: a bet's 24 h price change is a price move like a stock's
        prev_vals = await self._prev_values(session, [*a.holdings, *bets])
        sim_events = [e for e in a.events if not e.mechanical][:SIM_EVENTS]
        prev_odds = {e.market.id: pp for e in sim_events if (pp := _prev_prob(e.market)) is not None}
        prev_risks = self._snapshot_risks(a)
        moved_h = [h for h in [*a.holdings, *bets] if h.id in prev_vals and abs(prev_vals[h.id] - h.value_usd) >= 0.01]
        moved_e = [e for e in sim_events if e.market.id in prev_odds]
        t_df = risk.t_df(HORIZON)
        kw = quant.engine_kwargs(risk.engine)

        def state(vol_today: bool, prices: set[str], odds: set[str]) -> Any:
            holdings = [h if h.id in prices or h.id not in prev_vals
                        else h.model_copy(update={"value_usd": prev_vals[h.id]}) for h in a.holdings]
            events = []
            for e in a.events:
                pp = prev_odds.get(e.market.id)
                if pp is None or e.market.id in odds:
                    events.append(e)
                else:
                    events.append(dataclasses.replace(
                        e, market=e.market.model_copy(update={"prob_yes": pp[0], "prob_adj": pp[1]})))
            risks = a.risks if vol_today or prev_risks is None else {**a.risks, **prev_risks}
            old_bets = [b for b in bets if b.id in prev_vals and b.id not in prices]
            if not old_bets:
                return dataclasses.replace(a, holdings=holdings, events=events, risks=risks)
            bet_events = dict(getattr(a, "bet_events", {}) or {})
            for b in old_bets:  # the bet and the odds of the market it resolves on, as they were 24 h ago
                ev = bet_events.get(b.market_id or "")
                pp = _prev_prob(ev.market) if ev is not None else None
                if pp is not None:
                    bet_events[b.market_id] = dataclasses.replace(
                        ev, market=ev.market.model_copy(update={"prob_yes": pp[0], "prob_adj": pp[1]}))
            old = {b.id for b in old_bets}
            moved_bets = [b.model_copy(update={"value_usd": prev_vals[b.id]}) if b.id in old else b for b in bets]
            return dataclasses.replace(a, holdings=holdings, events=events, risks=risks, bets=moved_bets,
                                       bet_events=bet_events)

        def run(s: Any) -> tuple[float, dict]:
            inp = risk.sim_inputs(s, HORIZON)
            inp.pop("events")
            out = risk.engine.run(**inp, paths=SIM_PATHS, seed=SIM_SEED, student_t_df=t_df, **kw)
            return float(sum(h.value_usd for h in s.holdings) + sum(b.value_usd for b in getattr(s, "bets", []))), out

        def attribute() -> tuple[tuple[float, dict], tuple[float, dict], list[tuple[str, Any, float, float]]]:
            steps: list[tuple[str, Any, float, float]] = []
            prices: set[str] = set()
            odds: set[str] = set()
            vol_today = prev_risks is None
            first = run(state(vol_today, prices, odds))
            cur = first

            def step(kind: str, ref: Any) -> None:
                nonlocal cur
                nxt = run(state(vol_today, prices, odds))
                steps.append((kind, ref, float(nxt[1]["percentiles"]["p5"]) - float(cur[1]["percentiles"]["p5"]),
                              float(nxt[1]["expected"]) - float(cur[1]["expected"])))
                cur = nxt

            if not vol_today:
                vol_today = True
                step("vol", None)
            for h in moved_h:
                prices.add(h.id)
                step("price", h)
            for e in moved_e:
                odds.add(e.market.id)
                step("odds", e)
            return first, cur, steps

        (v0, y_out), (v1, t_out), steps = await asyncio.to_thread(attribute)
        yesterday, today = _forecast(v0, y_out), _forecast(v1, t_out)
        mats = materiality_for(a)
        total_bad = today.bad_case_usd - yesterday.bad_case_usd
        quiet = abs(total_bad) < QUIET_SHARE * max(v1, 1.0)
        tier, act_id = self._tier(quiet, moved_e, prev_odds, mats)
        drivers = self._drivers(steps, prev_vals, prev_odds, act_id)
        return MonitorChanges(as_of=datetime.now(UTC), horizon_days=HORIZON, forecast=today, yesterday=yesterday,
                              drivers=drivers, headline=self._headline(quiet, tier, act_id, total_bad, drivers),
                              tier=tier)

    def _drivers(self, steps: list[tuple[str, Any, float, float]], prev_vals: dict[str, float],
                 prev_odds: dict[str, tuple[float, float]], must: str | None = None) -> list[MonitorDriver]:
        """Top 3 named per kind (odds: moves >= 1 point; `must`, the event behind an 'act', always), the rest
        grouped."""
        out: list[MonitorDriver] = []
        rest: list[MonitorDriver] = []
        for kind in ("odds", "price", "vol"):
            rows = sorted((s for s in steps if s[0] == kind), key=lambda s: -abs(s[2]))
            if kind == "odds":  # sub-point moves are not worth a name: they go to "Other odds moves"
                def big(st: tuple) -> bool:
                    return abs(prev_odds[st[1].market.id][0] - float(st[1].market.prob_yes)) >= NAME_PTS

                rows.sort(key=lambda st: (st[1].market.id != must, not big(st)))  # stable: |effect| within
                named = [st for st in rows[:NAMED] if big(st) or st[1].market.id == must]
            else:
                named = rows[:NAMED]
            for _, ref, bad, exp in named:
                if kind == "vol":
                    out.append(MonitorDriver(kind="vol", label="Volatility estimates updated",
                                             effect_usd=round(bad, 2), effect_expected_usd=round(exp, 2)))
                else:
                    out.append(self._named(kind, ref, bad, exp, prev_vals, prev_odds))
            other = rows[len(named):] if kind != "vol" else []
            if other:
                rest.append(MonitorDriver(kind=kind, label="Other odds moves" if kind == "odds" else "Other price moves",
                                          effect_usd=round(sum(s[2] for s in other), 2),
                                          effect_expected_usd=round(sum(s[3] for s in other), 2)))
        out.sort(key=lambda d: -abs(d.effect_usd))
        return out + rest

    @staticmethod
    def _named(kind: str, ref: Any, bad: float, exp: float, prev_vals: dict[str, float],
               prev_odds: dict[str, tuple[float, float]]) -> MonitorDriver:
        if kind == "price":
            r = ref.value_usd / prev_vals[ref.id] - 1.0
            name = ref.symbol
            if getattr(ref, "asset_class", None) == "prediction" and getattr(ref, "name", None):
                subject = _words(short_event(ref.name, 32), 4)
                while " " in subject and subject.rsplit(" ", 1)[1].lower() in _TAIL:
                    subject = subject.rsplit(" ", 1)[0]
                name = f"{subject} {ref.symbol.title()} bet"
            label = f"{name} {'up' if r >= 0 else 'down'} {abs(r) * 100:.1f}%"
            return MonitorDriver(kind="price", label=_words(label, 8), symbol=ref.symbol,
                                 market_id=getattr(ref, "market_id", None) or None,  # a held bet: its market
                                 effect_usd=round(bad, 2), effect_expected_usd=round(exp, 2))
        m = ref.market
        p0 = prev_odds[m.id][0]
        subject = _words(short_event(m.question, 40), 6)
        while " " in subject and subject.rsplit(" ", 1)[1].lower() in _TAIL:
            subject = subject.rsplit(" ", 1)[0]
        p1 = float(m.prob_yes)
        a, b = _pct(p0), _pct(p1)
        if a == b:  # a move inside one whole percent: show the decimal
            a, b = f"{p0 * 100:.1f}%", f"{p1 * 100:.1f}%"
        label = f"{subject} odds {a}→{b}"
        return MonitorDriver(kind="odds", label=_words(label, 8), market_id=m.id,
                             effect_usd=round(bad, 2), effect_expected_usd=round(exp, 2))

    @staticmethod
    def _tier(quiet: bool, moved: list[Any], prev_odds: dict[str, tuple[float, float]],
              mats: dict[str, Any]) -> tuple[str, str | None]:
        """(tier, market_id of the event behind an 'act'). A quiet day is 'quiet', otherwise 'watch'; it is 'act' when
        an 'act' event moved >= 3 points toward its bad side or an event crossed its watch level toward it."""
        tier, act_id, act_move = ("quiet" if quiet else "watch"), None, 0.0
        for e in moved:
            p1, p0 = float(e.market.prob_yes), prev_odds[e.market.id][0]
            m = mat_of(mats, e.market.id)
            t, level = mat_tier(m), mat_level(m)
            up = str(getattr(m, "bad_side", None) or bad_side(e)) == "yes"
            crossed = level is not None and ((up and p0 < level <= p1) or (not up and p1 <= level < p0))
            move = abs(p1 - p0) * 100
            worse = (p1 > p0) == up  # toward the bad side; a move away from it is good news, not a call to act
            if (crossed or (t == "act" and worse and move >= MOVED_PTS)) and move > act_move:
                tier, act_id, act_move = "act", e.market.id, move
        return tier, act_id

    @staticmethod
    def _headline(quiet: bool, tier: str, act_id: str | None, total_bad: float, drivers: list[MonitorDriver]) -> str:
        if tier == "act" and act_id:
            d = next((x for x in drivers if x.kind == "odds" and x.market_id == act_id), None)
            if d is not None:
                line = f"Worth a look: {d.label}."
                return line if len(line) <= 90 else f"Worth a look: {_words(d.label, 5)}."
        if quiet:
            return "Quiet day. Your 90-day outlook barely moved."
        verb = "improved" if total_bad > 0 else "slipped"
        base = f"Your 90-day bad case {verb} {k_usd(abs(total_bad))}"
        named = [d for d in drivers if d.market_id or d.symbol or d.kind == "vol"]
        if named:
            d = named[0]
            reason = d.label if d.kind != "vol" else "updated volatility"
            for cand in (f"{base}, mostly {reason}.", f"{base}, mostly {_words(reason, 4)}."):
                if len(cand) <= 90:
                    return cand
        return f"{base}."

    # ------------------------------------------------------------ news
    async def _attach_news(self, a: Any, out: MonitorChanges) -> None:
        odds = sorted((d for d in out.drivers if d.kind == "odds" and d.market_id), key=lambda d: -abs(d.effect_usd))
        picked = 0
        for d in odds:
            if picked >= NEWS_DRIVERS:
                break
            ev = a.event(d.market_id)
            if ev is None or ev.market.change_24h is None or abs(float(ev.market.change_24h)) < NEWS_MIN_PTS:
                continue
            picked += 1
            hit = await get_cache().get(f"monitor:news:{d.market_id}")
            if isinstance(hit, dict):
                d.why = hit.get("why") or None
                d.sources = [NewsSource.model_validate(s) for s in hit.get("sources") or []]
            elif d.market_id not in self._news_inflight:
                self._news_inflight.add(d.market_id)
                stocks = [x.symbol for x in sorted(ev.exposures, key=lambda x: -abs(x.impact_yes_usd - x.impact_no_usd))
                          if _stock_symbol(a, x.holding_id)][:FINNHUB_STOCKS]
                self._spawn(self.fill_news(ev.market, stocks))

    async def fill_news(self, market: Market, symbols: list[str] | None = None) -> dict:
        """Fetch headlines, compress them to a why-line and cache the result (30 min; failures 5 min). Never raises."""
        result: dict = {"why": None, "sources": []}
        try:
            articles = await self._finnhub(market, symbols or [])
            if not articles:
                articles = await self._gdelt(market.question)
            sources = []
            for art in articles[:5]:
                title, url = str(art.get("title") or "").strip(), str(art.get("url") or "").strip()
                if title and url.startswith("http"):
                    sources.append({"title": title[:200], "url": url,
                                    "domain": str(art.get("domain") or urlparse(url).netloc or "") or None})
            result["sources"] = sources[:3]
            if sources:
                result["why"] = await self._why(market, sources) or _words(sources[0]["title"], 16)
        except Exception:
            log.info("monitor: news for %s unavailable", market.id, exc_info=True)
        finally:
            self._news_inflight.discard(market.id)
        with contextlib.suppress(Exception):
            await get_cache().set(f"monitor:news:{market.id}", result, NEWS_TTL if result["sources"] else NEWS_FAIL_TTL)
        return result

    async def _finnhub_feed(self, path: str, params: dict[str, str], key: str) -> list[dict]:
        async def fetch() -> list[dict]:
            r = await _news_client().get(f"{FINNHUB_URL}/{path}", params={**params, "token": key},
                                         timeout=NEWS_TIMEOUT)
            if r.status_code != 200:
                raise RuntimeError(f"finnhub {path} {r.status_code}")  # not cached: retried on the next fill
            data = orjson.loads(r.content)
            return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []

        tag = ":".join(f"{k}={v}" for k, v in sorted(params.items()) if k != "from" and k != "to")
        try:
            return await cached(f"monitor:finnhub:{path}:{tag}", FINNHUB_FEED_TTL, fetch)
        except Exception:
            log.info("monitor: finnhub %s unavailable", path, exc_info=True)
            return []

    async def _finnhub(self, market: Market, symbols: list[str]) -> list[dict]:
        """Headlines about the market from Finnhub (general + crypto feeds, company news for `symbols`), shaped like
        GDELT's articles ({title, url, domain}). [] without a key or a match."""
        key = get_settings().finnhub_api_key
        q = news_query(market.question)
        if not key or not q:
            return []
        today = datetime.now(UTC).date()
        span = {"from": (today - timedelta(days=2)).isoformat(), "to": today.isoformat()}
        feeds = [self._finnhub_feed("news", {"category": c}, key) for c in FINNHUB_FEEDS]
        feeds += [self._finnhub_feed("company-news", {"symbol": s, **span}, key) for s in symbols]
        pool = [a for feed in await asyncio.gather(*feeds) for a in feed]
        return [{"title": a["headline"], "url": a.get("url") or "", "domain": a.get("source") or None}
                for a in match_articles(q, pool, time.time())]

    async def _gdelt(self, question: str) -> list[dict]:
        q = news_query(question)
        if not q:
            return []
        params = {"query": f"{q} sourcelang:english", "mode": "artlist", "format": "json", "maxrecords": "5",
                  "timespan": "24h", "sort": "hybridrel"}
        if time.monotonic() < self._gdelt_down_until:
            return []
        async with self._gdelt_lock:  # GDELT allows one request every 5 s
            wait = GDELT_GAP_S - (time.monotonic() - self._gdelt_last)
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                r = await _news_client().get(GDELT_URL, params=params, headers={"User-Agent": NEWS_UA},
                                             timeout=NEWS_TIMEOUT)
            finally:
                self._gdelt_last = time.monotonic()
        if r.status_code == 429:
            self._gdelt_down_until = time.monotonic() + GDELT_BACKOFF_S
        if r.status_code != 200:
            return []
        try:
            data = orjson.loads(r.content)
        except orjson.JSONDecodeError:  # GDELT answers errors as plain text
            return []
        arts = data.get("articles") if isinstance(data, dict) else None
        return [x for x in arts or [] if isinstance(x, dict)]

    async def _why(self, market: Market, sources: list[dict]) -> str | None:
        llm = getattr(self.c, "llm", None)
        if llm is None or not getattr(llm, "available", False):
            return None
        try:
            ch = market.change_24h or 0.0
            user = orjson.dumps({"event": market.question, "odds_now": _pct(float(market.prob_yes)),
                                 "change_24h_pts": round(float(ch), 1),
                                 "headlines": [s["title"] for s in sources]}).decode()
            data = await asyncio.wait_for(llm.complete_json(WHY_SYSTEM, user, max_tokens=80), 6.0)
        except Exception:
            log.info("monitor: why-line LLM failed", exc_info=True)
            return None
        why = str(data.get("why") or "").strip() if isinstance(data, dict) else ""
        return _words(why, 12).rstrip(",;") or None


def monitor_service(container: Any) -> MonitorServiceImpl:
    """The container's monitor service (attached on first use when the container does not define one)."""
    svc = getattr(container, "monitor", None)
    if svc is None:
        svc = container.__dict__.get("_monitor_svc")
        if svc is None:
            svc = MonitorServiceImpl(container)
            container.__dict__["_monitor_svc"] = svc
    return svc
