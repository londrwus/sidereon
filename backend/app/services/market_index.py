"""MarketIndex: ingest Polymarket + Kalshi (+ World when WORLD_API_KEY is set), dedup, keep in memory (+ cache + disk snapshot), BM25 search blended with
embeddings / rerank when those providers are available."""

from __future__ import annotations

import asyncio
import base64
import logging
import math
import re
import time
from collections import OrderedDict
from datetime import UTC, datetime, timedelta

import httpx
import numpy as np
import orjson
from rank_bm25 import BM25Okapi

from app.core.cache import cached, get_cache
from app.core.db import Database, init_db
from app.core.http import get_client
from app.domain.models import Market, PricePoint, SolanaMarketInfo
from app.providers.markets.base import CATEGORY_KEYS, CATEGORY_LABELS, MarketProvider, normalize_category
from app.providers.markets.kalshi import KalshiProvider
from app.providers.markets.polymarket import JupiterTradableIndex, PolymarketProvider
from app.providers.markets.world import WorldProvider
from app.services.market_quality import is_dead, is_decided, is_expired, is_live
from app.services.outcomes import signature, twins

log = logging.getLogger(__name__)

SNAPSHOT_KEY = "markets:snapshot"
KALSHI_SHARE = 0.25
WORLD_LIMIT = 400  # on top of the ingest limit: World is a smaller catalog
INITIAL_LOAD_TIMEOUT_S = 45.0
QUOTE_TTL_S = 15.0
EMBED_BATCH = 128
EMBED_QUERY_TIMEOUT_S = 1.0  # callers without a budget (belief matching) wait this long for a new query vector
EMBED_QUERY_BG_TIMEOUT_S = 8.0  # the embedding call itself keeps running this long in the background
SEARCH_EMBED_BUDGET_S = 0.3  # a new search answers on BM25 alone after this; the vector serves the next request
RERANK_TIMEOUT_S = 1.5
QUERY_VEC_LRU = 2048
QUERY_VEC_TTL_S = 7 * 24 * 3600
QUERY_VEC_PERSIST = 256  # most recent query vectors kept across restarts (meta table)
QUERY_VEC_KEY = "search:qvecs"
COMMON_QUERIES = ("bitcoin", "ethereum", "solana", "crypto", "fed rates", "fed rate cut", "inflation", "recession",
                  "interest rates", "election", "trump", "president", "nvidia", "tesla", "apple", "ai", "oil",
                  "gold", "stocks", "s&p 500", "china", "ukraine", "tariffs", "economy", "politics", "geopolitics",
                  "tech", "sports")
SEARCH_TTL_S = 120.0
SEARCH_RESOLVED = 0.003  # priced beyond [0.3%, 99.7%]: resolved in all but name, never a search answer
SEARCH_DECIDED_WEIGHT = 0.4  # [0.3%, 1%] / [99%, 99.7%]: still listed (a belief can be a long shot), ranked lower
TWIN_SCAN = 60
EXPLORE_SORTS = ("trending", "movers", "ending", "new")
EXPLORE_POOL_TTL_S = 60.0
EXPLORE_VENUE_ORDER = ("polymarket", "kalshi", "world")  # the explore grid rotates through venues in this order
EXPLORE_PER_EVENT = 2  # trending/movers/new: at most this many outcomes of one event, so one ladder can't fill a page
MOVER_MIN_VOLUME_24H = 1000.0
MOVER_MIN_HOURS_LEFT = 24
TWIN_CANDIDATES = 25

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "the",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "by",
        "with",
        "will",
        "be",
        "is",
        "are",
        "was",
        "were",
        "this",
        "that",
        "it",
        "its",
        "or",
        "and",
        "as",
        "from",
        "than",
        "before",
        "after",
        "who",
        "what",
        "which",
        "when",
        "where",
        "how",
        "does",
        "do",
        "did",
        "any",
        "there",
        "their",
        "his",
        "her",
        "into",
        "over",
        "under",
        "between",
        "during",
        "until",
    ]
)
SYNONYMS: dict[str, list[str]] = {
    "fed": ["federal", "reserve", "fomc", "rate"],
    "fomc": ["fed", "federal", "rate"],
    "rate": ["fed", "interest"],
    "cut": ["decrease", "lower"],
    "decrease": ["cut"],
    "hike": ["increase", "raise"],
    "increase": ["hike"],
    "hold": ["unchanged", "change"],
    "pause": ["unchanged", "change"],
    "interest": ["rate", "fed"],
    "btc": ["bitcoin"],
    "bitcoin": ["btc"],
    "eth": ["ethereum"],
    "ethereum": ["eth"],
    "sol": ["solana"],
    "solana": ["sol"],
    "crypto": ["bitcoin", "ethereum", "solana", "cryptocurrency"],
    "cpi": ["inflation"],
    "inflation": ["cpi"],
    "recession": ["gdp", "nber"],
    "gdp": ["recession", "growth"],
    "jobs": ["payroll", "unemployment"],
    "unemployment": ["jobs", "payroll"],
    "nvda": ["nvidia"],
    "nvidia": ["nvda"],
    "tsla": ["tesla"],
    "tesla": ["tsla", "musk"],
    "aapl": ["apple"],
    "msft": ["microsoft"],
    "googl": ["google", "alphabet"],
    "amzn": ["amazon"],
    "ai": ["openai", "artificial", "intelligence"],
    "tariff": ["trade", "tariffs"],
    "election": ["president", "presidential"],
    "stocks": ["s&p", "nasdaq", "spx"],
    "sp500": ["s&p", "spx"],
    "spx": ["s&p"],
    "oil": ["wti", "crude"],
    "gold": ["xau"],
    "shutdown": ["government"],
    "china": ["taiwan", "xi"],
}
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9&\.]*")


EXTRA_TTL_S = 600.0  # an on-demand market's details; its live price comes from `get`'s quote path anyway
EXTRA_MISS_TTL_S = 120.0
EXTRA_TIMEOUT_S = 6.0

def _stem(t: str) -> str:
    t = t.strip(".")
    if len(t) > 4 and t.endswith("ies"):
        return t[:-3] + "y"
    if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
        return t[:-1]
    return t


def tokenize(text: str) -> list[str]:
    return [_stem(t) for t in _TOKEN_RE.findall((text or "").lower()) if t not in STOPWORDS and len(t) > 1]


def expand_query(q: str) -> list[str]:
    toks = tokenize(q)
    out = list(toks)
    for t in toks:
        out.extend(_stem(s) for s in SYNONYMS.get(t, []))
    return out


def _doc_text(m: Market) -> str:
    return " ".join([m.question, m.question, " ".join(m.tags), m.category or "", (m.description or "")[:400]])


def _prior(m: Market) -> float:
    """Search prior: liquid, still-uncertain, not-about-to-expire markets carry more portfolio information.

    A dead book (no trades today, little resting liquidity) is a stale quote: it ranks well below a live twin."""
    activity = m.volume_24h_usd + 0.01 * m.volume_usd + 0.02 * m.liquidity_usd
    pop = 1.0 + 0.15 * math.log10(1.0 + activity)
    if m.volume_24h_usd < 100:  # nobody traded it today: the quote is stale, prefer a live twin
        pop *= 0.6
    info = 0.8 + 0.2 * min(1.0, m.prob_yes * (1.0 - m.prob_yes) / 0.09)
    if m.end_date is not None:
        hours = (m.end_date - datetime.now(UTC)).total_seconds() / 3600.0
        if hours < 36:
            info *= 0.85
    return pop * info


def _group_key(m: Market) -> str:
    if m.venue == "polymarket":
        return m.url.split("/event/", 1)[-1].split("/", 1)[0]
    return m.url.rsplit("/", 1)[-1]


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _norm_q(q: str) -> str:
    return " ".join(tokenize(q))


class MarketIndexImpl:
    def __init__(self, container) -> None:
        self.container = container
        self.settings = container.settings
        self._http = get_client("markets", timeout=self.settings.http_timeout_seconds)
        self.polymarket = PolymarketProvider(self._http)
        self.kalshi = KalshiProvider(self._http)
        self.world = WorldProvider(self._http, getattr(self.settings, "world_api_key", None))
        self.providers: dict[str, MarketProvider] = {"polymarket": self.polymarket, "kalshi": self.kalshi,
                                                     "world": self.world}
        self.jupiter = JupiterTradableIndex(self._http)
        self._markets: list[Market] = []
        self._by_id: dict[str, Market] = {}
        self._bm25: BM25Okapi | None = None
        self._pop = np.zeros(0)
        self._searchable = np.zeros(0, dtype=bool)
        self._end_ts = np.zeros(0)
        self._emb: np.ndarray | None = None
        self._emb_cache: dict[str, np.ndarray] = {}
        self._qvecs: OrderedDict[str, np.ndarray] = OrderedDict()  # query -> unit vector (LRU)
        self._qvec_tasks: dict[str, asyncio.Task] = {}
        self._qvecs_loaded = False
        self._qvecs_saved_at = 0.0
        self._quotes: dict[str, tuple[float, Market]] = {}
        # markets outside the loaded pages, fetched on demand by id (links, held positions): id -> (when, market|None)
        self._extra: dict[str, tuple[float, Market | None]] = {}
        self._extra_tasks: dict[str, asyncio.Task] = {}
        self._searches: dict[tuple[str, int], tuple[float, list[str]]] = {}
        self._explore_pool: tuple[int, float, list[Market]] | None = None
        self._inflight: asyncio.Task | None = None
        self._bg: set[asyncio.Task] = set()
        self.last_refresh: datetime | None = None

    def _db(self) -> Database:
        return init_db(self.settings.database_path)

    # ------------------------------------------------------------ status
    @property
    def indexed_count(self) -> int:
        return len(self._markets)

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    # ------------------------------------------------------------ ingest
    async def refresh(self) -> int:
        if self._inflight and not self._inflight.done():
            return await asyncio.shield(self._inflight)
        self._inflight = asyncio.create_task(self._refresh())
        return await asyncio.shield(self._inflight)

    async def _refresh(self) -> int:
        t0 = time.monotonic()
        limit = self.settings.market_ingest_limit
        n_kalshi = int(limit * KALSHI_SHARE)
        results = await asyncio.gather(
            self.polymarket.fetch_markets(limit - n_kalshi),
            self.kalshi.fetch_markets(n_kalshi),
            *([self.world.fetch_markets(WORLD_LIMIT)] if self.world.enabled else []),
            return_exceptions=True,
        )
        merged: list[Market] = []
        for venue, res in zip(("polymarket", "kalshi", "world"), results):
            if isinstance(res, BaseException) or not res:
                log.warning(
                    "%s ingest failed or empty (%s); keeping previous markets",
                    venue,
                    res if isinstance(res, BaseException) else "0 markets",
                )
                merged.extend(m for m in self._markets if m.venue == venue)
            else:
                merged.extend(res)
        if not merged:
            merged = await self._load_snapshot()
            if not merged:
                return len(self._markets)
            log.warning("market ingest failed everywhere; serving disk snapshot (%s markets)", len(merged))
        else:
            self._spawn(self._save_snapshot(merged))
        self._install(self._dedup(merged))
        self.last_refresh = datetime.now(UTC)
        log.info("market index: %s markets in %.1fs", len(self._markets), time.monotonic() - t0)
        self._spawn(self._refresh_jupiter())
        self._spawn(self._embed_docs())
        return len(self._markets)

    @staticmethod
    def _dedup(markets: list[Market]) -> list[Market]:
        best: dict[str, Market] = {}
        by_q: dict[tuple[str, str, str], str] = {}
        for m in markets:
            if m.id in best and best[m.id].volume_24h_usd >= m.volume_24h_usd:
                continue
            key = (m.venue, _norm_q(m.question), m.end_date.date().isoformat() if m.end_date else "")
            other = by_q.get(key)
            if other and other != m.id:
                if best[other].volume_24h_usd >= m.volume_24h_usd:
                    continue
                best.pop(other, None)
            by_q[key] = m.id
            best[m.id] = m
        return sorted(best.values(), key=lambda m: m.volume_24h_usd, reverse=True)

    @staticmethod
    def _normalize(m: Market) -> Market:
        cat = normalize_category(m.category)
        return m if cat == m.category else m.model_copy(update={"category": cat})

    def _install(self, markets: list[Market]) -> None:
        markets = [self._normalize(m) for m in markets]  # snapshots from older builds carry legacy category keys
        if self.jupiter.ids:
            markets = [self._with_tradable(m) for m in markets]
        corpus = [tokenize(_doc_text(m)) or ["_"] for m in markets]
        bm25 = BM25Okapi(corpus) if corpus else None
        pop = np.array([_prior(m) * (SEARCH_DECIDED_WEIGHT if is_decided(m) else 1.0) for m in markets])
        searchable = np.array([not is_dead(m) and SEARCH_RESOLVED <= m.prob_yes <= 1.0 - SEARCH_RESOLVED
                               for m in markets], dtype=bool)
        end_ts = np.array([m.end_date.timestamp() if m.end_date else np.inf for m in markets], dtype=np.float64)
        emb = self._emb_matrix(markets)
        self._markets, self._by_id, self._bm25, self._pop, self._searchable, self._end_ts, self._emb = (
            markets,
            {m.id: m for m in markets},
            bm25,
            pop,
            searchable,
            end_ts,
            emb,
        )
        self._quotes.clear()
        self._searches.clear()
        self._explore_pool = None

    def _with_tradable(self, m: Market) -> Market:
        if m.venue != "polymarket":
            return m
        ok = self.jupiter.known(m.id.split(":", 1)[1])
        if ok is None:
            ok = bool(m.solana and m.solana.tradable)
        if m.solana and m.solana.tradable == ok:
            return m
        sol = m.solana.model_copy(update={"tradable": ok}) if m.solana else SolanaMarketInfo(tradable=ok)
        return m.model_copy(update={"solana": sol})

    def _apply_tradable(self) -> None:
        markets = [self._with_tradable(m) for m in self._markets]
        self._markets = markets
        self._by_id = {m.id: m for m in markets}
        self._quotes = {k: (t, self._with_tradable(m)) for k, (t, m) in self._quotes.items()}
        self._explore_pool = None

    def mark_tradable(self, market_id: str, ok: bool) -> None:
        """Record a point lookup (hedge quote) so lists, risk and hedges all agree on the Solana flag."""
        if not market_id.startswith("polymarket:"):
            return
        native = market_id.split(":", 1)[1]
        if self.jupiter.known(native) is ok:
            return
        self.jupiter.mark(native, ok)
        self._apply_tradable()

    async def _refresh_jupiter(self) -> None:
        try:
            ids = await self.jupiter.refresh()
        except Exception:
            log.exception("jupiter tradable refresh failed")
            return
        if ids:
            self._apply_tradable()
            log.info(
                "jupiter prediction: %s polymarket markets tradable on Solana",
                sum(1 for m in self._markets if m.solana and m.solana.tradable),
            )

    async def _save_snapshot(self, markets: list[Market]) -> None:
        payload = [m.model_dump(mode="json") for m in markets]
        try:
            await get_cache().set(SNAPSHOT_KEY, payload, ttl=6 * 3600)
            data = orjson.dumps(payload)
            await asyncio.to_thread(self._db().set_meta, SNAPSHOT_KEY, data)
        except Exception:
            log.exception("could not save market snapshot")

    async def _load_snapshot(self) -> list[Market]:
        try:
            payload = await get_cache().get(SNAPSHOT_KEY)
            if payload is None:
                raw = await asyncio.to_thread(self._db().get_meta, SNAPSHOT_KEY)
                payload = orjson.loads(raw) if raw else None
            markets = [Market.model_validate(x) for x in payload or []]
            # a snapshot from a keyed run must not show World odds once the key is gone
            return [m for m in markets if m.venue != "world" or self.world.enabled]
        except Exception:
            log.exception("could not load market snapshot")
            return []

    async def warm_start(self) -> int:
        """Serve the last snapshot (DB) while the first ingest of this process runs (~10 s), so requests right after
        a restart do not wait for it; the refresh replaces it as soon as it lands."""
        if not self._markets:
            snap = await self._load_snapshot()
            if snap and not self._markets:
                self._install(self._dedup(snap))
                log.info("market index: serving the %s-market snapshot until the first refresh", len(self._markets))
        return len(self._markets)

    async def _ensure_loaded(self) -> None:
        if self._markets:
            return
        try:
            await asyncio.wait_for(self.refresh(), INITIAL_LOAD_TIMEOUT_S)
        except TimeoutError:
            log.warning("initial market load timed out; trying snapshot")
        if not self._markets:
            snap = await self._load_snapshot()
            if snap:
                self._install(self._dedup(snap))

    # ------------------------------------------------------------ embeddings (optional)
    def _embedder(self):
        try:
            emb = self.container.embedder
            return emb if emb is not None and getattr(emb, "available", False) else None
        except Exception:  # noqa: BLE001 - ImportError/AttributeError while the AI layer is not there yet
            return None

    def _reranker(self):
        try:
            rr = self.container.reranker
            return rr if rr is not None and getattr(rr, "available", False) else None
        except Exception:  # noqa: BLE001
            return None

    def _emb_matrix(self, markets: list[Market]) -> np.ndarray | None:
        if not self._emb_cache or not markets:
            return None
        dim = len(next(iter(self._emb_cache.values())))
        mat = np.zeros((len(markets), dim), dtype=np.float32)
        for i, m in enumerate(markets):
            v = self._emb_cache.get(m.id)
            if v is not None:
                mat[i] = v
        return mat

    async def _embed_docs(self) -> None:
        emb = self._embedder()
        if not emb:
            return
        todo = [m for m in self._markets if m.id not in self._emb_cache]
        for i in range(0, len(todo), EMBED_BATCH):
            batch = todo[i : i + EMBED_BATCH]
            try:
                vecs = await emb.embed([f"{m.question}. {' '.join(m.tags)}" for m in batch])
            except Exception:
                log.exception("embedding batch failed")
                return
            if not vecs:
                return
            for m, v in zip(batch, vecs):
                a = np.asarray(v, dtype=np.float32)
                n = float(np.linalg.norm(a))
                self._emb_cache[m.id] = a / n if n else a
        self._emb = self._emb_matrix(self._markets)
        log.info("market embeddings ready: %s", len(self._emb_cache))
        self._spawn(self._warm_queries())

    # query vectors: in-process LRU in front of the cache, filled in the background, persisted across restarts
    def _qvec_get(self, key: str) -> np.ndarray | None:
        v = self._qvecs.get(key)
        if v is not None:
            self._qvecs.move_to_end(key)
        return v

    def _qvec_put(self, key: str, vec: list[float] | np.ndarray) -> np.ndarray | None:
        a = np.asarray(vec, dtype=np.float32)
        n = float(np.linalg.norm(a))
        if not n:
            return None
        unit = a / n
        self._qvecs[key] = unit
        self._qvecs.move_to_end(key)
        while len(self._qvecs) > QUERY_VEC_LRU:
            self._qvecs.popitem(last=False)
        return unit

    async def _fetch_qvec(self, emb, key: str, q: str) -> np.ndarray | None:
        async def fetch():
            try:
                vecs = await asyncio.wait_for(emb.embed([q]), EMBED_QUERY_BG_TIMEOUT_S)
            except Exception:  # noqa: BLE001
                return None
            return vecs[0] if vecs else None

        v = await cached(f"qemb:{key}", QUERY_VEC_TTL_S, fetch)
        unit = self._qvec_put(key, v) if v else None
        if unit is not None and time.monotonic() - self._qvecs_saved_at > 30.0:
            self._qvecs_saved_at = time.monotonic()
            self._spawn(self._save_qvecs())
        return unit

    async def _query_vec(self, q: str, budget: float | None = None) -> np.ndarray | None:
        """Unit query vector. Waits at most `budget` s (default EMBED_QUERY_TIMEOUT_S) for a new one; the embedding
        call keeps running in the background and fills the LRU for the next request."""
        emb = self._embedder()
        if not emb or self._emb is None:
            return None
        key = q.lower()
        hit = self._qvec_get(key)
        if hit is not None:
            return hit
        task = self._qvec_tasks.get(key)
        if task is None:
            task = asyncio.create_task(self._fetch_qvec(emb, key, q))
            self._qvec_tasks[key] = task
            task.add_done_callback(lambda t, k=key: self._qvec_tasks.pop(k, None))
        try:
            return await asyncio.wait_for(asyncio.shield(task), EMBED_QUERY_TIMEOUT_S if budget is None else budget)
        except Exception:  # noqa: BLE001 - TimeoutError: still running in the background
            return None

    async def _warm_queries(self) -> None:
        """Previous sessions' query vectors (meta table) and the common queries, embedded in one batch."""
        emb = self._embedder()
        if not emb or self._emb is None:
            return
        dim = self._emb.shape[1]
        if not self._qvecs_loaded:
            self._qvecs_loaded = True
            try:
                raw = await asyncio.to_thread(self._db().get_meta, QUERY_VEC_KEY)
                data = orjson.loads(raw) if raw else {}
                if data.get("dim") == dim:
                    for key, b64 in data.get("items", []):
                        if key not in self._qvecs:
                            self._qvec_put(key, np.frombuffer(base64.b64decode(b64), dtype=np.float32))
            except Exception:
                log.warning("could not load saved query vectors", exc_info=True)
        todo = [q for q in COMMON_QUERIES if q not in self._qvecs]
        if todo:
            try:
                vecs = await asyncio.wait_for(emb.embed(todo), EMBED_QUERY_BG_TIMEOUT_S)
            except Exception:  # noqa: BLE001
                vecs = None
            for q, v in zip(todo, vecs or []):
                if v and len(v) == dim:
                    self._qvec_put(q, v)
        log.info("query vectors warm: %s", len(self._qvecs))

    async def _save_qvecs(self) -> None:
        if self._emb is None or not self._qvecs:
            return
        await asyncio.sleep(1.0)  # batch a burst of new queries into one write
        items = list(self._qvecs.items())[-QUERY_VEC_PERSIST:]
        data = {"dim": int(self._emb.shape[1]),
                "items": [[k, base64.b64encode(v.astype(np.float32).tobytes()).decode()] for k, v in items]}
        try:
            await asyncio.to_thread(self._db().set_meta, QUERY_VEC_KEY, orjson.dumps(data))
        except Exception:
            log.warning("could not save query vectors", exc_info=True)

    def vectors(self, ids: list[str]) -> dict[str, np.ndarray]:
        """Unit document embeddings already computed at ingest (no network)."""
        return {i: self._emb_cache[i] for i in ids if i in self._emb_cache}

    async def query_vector(self, q: str) -> np.ndarray | None:
        """Unit query embedding (cached 1 h), None without an embedder."""
        return await self._query_vec(q)

    # ------------------------------------------------------------ queries
    async def search(self, q: str, limit: int = 20) -> list[Market]:
        await self._ensure_loaded()
        q = (q or "").strip()
        limit = max(1, min(limit, 100))
        markets, bm25 = self._markets, self._bm25
        if not q or bm25 is None:
            return await self.trending(limit)
        key = (q.lower(), limit)
        hit = self._searches.get(key)
        if hit and time.monotonic() - hit[0] < SEARCH_TTL_S:
            return [self._by_id[i] for i in hit[1] if i in self._by_id]
        toks = expand_query(q)
        scores = bm25.get_scores(toks) if toks else np.zeros(len(markets))
        scores = np.asarray(scores, dtype=np.float64) * self._pop
        top = float(scores.max()) if scores.size else 0.0
        lex = scores / top if top > 0 else scores
        final = lex
        qv = await self._query_vec(q, budget=SEARCH_EMBED_BUDGET_S)
        partial = qv is None and self._emb is not None and self._embedder() is not None
        if qv is not None and self._emb is not None and self._emb.shape[1] == qv.shape[0]:
            cos = np.clip(self._emb @ qv, 0.0, 1.0)
            final = 0.55 * lex + 0.45 * cos
        if final.size == len(markets) and self._searchable.size == len(markets):
            open_now = self._searchable & (self._end_ts > time.time())  # expired, dead and resolved never show
            final = np.where(open_now, final, 0.0)
        order = np.argsort(-final)
        cands = [int(i) for i in order[: max(limit * 3, 30)] if final[i] > 0]
        # a new query whose vector is late: answer on BM25 now, finish (vector + rerank) in the background
        rr = None if partial else self._reranker()
        if partial and markets is self._markets:
            self._spawn(self._finish_search(q, limit))
        if rr and len(cands) > 1:
            docs = [markets[i].question for i in cands[:30]]
            rerank = asyncio.ensure_future(rr.rerank(q, docs, top_k=min(limit, len(docs))))
            try:
                ranked = await asyncio.wait_for(asyncio.shield(rerank), RERANK_TIMEOUT_S)
            except Exception:  # noqa: BLE001 - slow: answer without it; the finished call fills the rerank cache
                rerank.add_done_callback(lambda t: t.cancelled() or t.exception())
                ranked, partial = None, True
            if ranked:
                # rerank decides relevance, the liquidity prior breaks near-ties: a live Fed market beats a dead twin
                pmax = float(self._pop[cands[:30]].max()) or 1.0
                scored = sorted(((float(sc) * (0.6 + 0.4 * float(self._pop[cands[i]]) / pmax), cands[i])
                                 for i, sc in ranked if 0 <= i < len(docs)), reverse=True)
                head = [c for _, c in scored]
                cands = head + [c for c in cands if c not in head]
        out = self._prefer_polymarket([markets[i] for i in cands])[:limit]
        if markets is self._markets and not partial:  # BM25-only answers are recomputed once the vector lands
            self._searches[key] = (time.monotonic(), [m.id for m in out])
        return out

    async def _finish_search(self, q: str, limit: int) -> None:
        """Once the late query vector lands, run the full search so the next identical request is a cache hit."""
        task = self._qvec_tasks.get(q.lower())
        if task is not None:
            try:
                await task
            except Exception:  # noqa: BLE001
                return
        if self._qvec_get(q.lower()) is not None:
            await self.search(q, limit)

    @staticmethod
    def _prefer_polymarket(ranked: list[Market]) -> list[Market]:
        """Drop a Kalshi market when a Polymarket twin (same question, same strike and date) is also in the results:
        one row per question, on the venue that is executable on Solana."""
        poly = [m for m in ranked[:TWIN_SCAN] if m.venue == "polymarket"]
        return [m for i, m in enumerate(ranked)
                if not (m.venue == "kalshi" and i < TWIN_SCAN and any(twins(m, p) for p in poly))]

    async def trending(self, limit: int = 20, category: str | None = None) -> list[Market]:
        await self._ensure_loaded()
        limit = max(1, min(limit, 200))
        cat = (category or "").strip().lower() or None
        if cat:
            key = normalize_category(cat)
            pool = [m for m in self._markets if (m.category or "") == key or cat in m.tags]
        else:
            pool = [m for m in self._markets if m.category != "sports"]
        now = datetime.now(UTC)
        pool = [m for m in pool if not is_expired(m, now) and not is_dead(m)]
        pool = [m for m in pool if 0.03 <= m.prob_yes <= 0.97] or pool
        out: list[Market] = []
        per_group: dict[str, int] = {}
        for m in sorted(pool, key=lambda m: m.volume_24h_usd, reverse=True):
            g = _group_key(m)
            if per_group.get(g, 0) >= 2:
                continue
            per_group[g] = per_group.get(g, 0) + 1
            out.append(m)
            if len(out) >= limit:
                break
        return out

    # ------------------------------------------------------------ explore
    @staticmethod
    def drop_kalshi_twins(markets: list[Market]) -> list[Market]:
        """Drop every Kalshi market that asks the same question as a listed Polymarket market (Polymarket is
        executable on Solana). Candidates come from an inverted index over question signatures, so each Kalshi market
        is compared with a few dozen Polymarket ones instead of all of them."""
        poly = [m for m in markets if m.venue == "polymarket"]
        if not poly or len(poly) == len(markets):
            return markets
        index: dict[str, list[int]] = {}
        for i, m in enumerate(poly):
            for tok in signature(m.question):
                index.setdefault(tok, []).append(i)
        drop: set[str] = set()
        for k in markets:
            if k.venue != "kalshi":
                continue
            shared: dict[int, int] = {}
            for tok in signature(k.question):
                for i in index.get(tok, ()):
                    shared[i] = shared.get(i, 0) + 1
            best = sorted(shared, key=shared.__getitem__, reverse=True)[:TWIN_CANDIDATES]
            if any(twins(k, poly[i]) for i in best):
                drop.add(k.id)
        return [m for m in markets if m.id not in drop]

    def _explorable(self) -> list[Market]:
        """Live (open, traded, undecided) markets without Kalshi twins; rebuilt per install and at most every minute."""
        cache = self._explore_pool
        if cache and cache[0] == id(self._markets) and time.monotonic() - cache[1] < EXPLORE_POOL_TTL_S:
            return cache[2]
        now = datetime.now(UTC)
        pool = self.drop_kalshi_twins([m for m in self._markets if is_live(m, now)])
        self._explore_pool = (id(self._markets), time.monotonic(), pool)
        return pool

    @staticmethod
    def _cap_per_event(ranked: list[Market], cap: int = EXPLORE_PER_EVENT) -> list[Market]:
        seen: dict[str, int] = {}
        out = []
        for m in ranked:
            g = m.event_id or _group_key(m)
            if seen.get(g, 0) >= cap:
                continue
            seen[g] = seen.get(g, 0) + 1
            out.append(m)
        return out

    @staticmethod
    def _mix_venues(ranked: list[Market]) -> list[Market]:
        """Round-robin over venues (Polymarket, Kalshi, World), each keeping its own order, so every page shows
        every venue instead of the highest-volume one filling the first pages. A venue that runs out drops out."""
        lanes: dict[str, list[Market]] = {}
        for m in ranked:
            lane = "kalshi" if m.venue in ("kalshi", "dflow") else "polymarket" if m.venue == "jupiter" else m.venue
            lanes.setdefault(lane, []).append(m)
        order = [v for v in EXPLORE_VENUE_ORDER if v in lanes] + [v for v in lanes if v not in EXPLORE_VENUE_ORDER]
        queues = [lanes[v] for v in order]
        out: list[Market] = []
        for i in range(max((len(q) for q in queues), default=0)):
            out.extend(q[i] for q in queues if i < len(q))
        return out

    @classmethod
    def rank_explore(cls, pool: list[Market], sort: str, now: datetime | None = None) -> list[Market]:
        """trending: 24h volume; movers: |24h change| (needs a change and some volume today); ending: soonest end
        first; new: most recently opened first. All but "ending" keep at most two outcomes per event. Every sort
        is then interleaved across venues (see _mix_venues)."""
        now = now or datetime.now(UTC)
        if sort == "movers":  # markets resolving within a day converge to 0/1: that is settlement, not news
            soon = now + timedelta(hours=MOVER_MIN_HOURS_LEFT)
            ranked = sorted((m for m in pool if m.change_24h and m.volume_24h_usd >= MOVER_MIN_VOLUME_24H
                             and (m.end_date is None or _aware(m.end_date) > soon)),
                            key=lambda m: (abs(m.change_24h or 0.0), m.volume_24h_usd), reverse=True)
        elif sort == "ending":
            return cls._mix_venues(sorted((m for m in pool if m.end_date is not None), key=lambda m: _aware(m.end_date)))
        elif sort == "new":
            ranked = sorted((m for m in pool if m.start_date is not None and _aware(m.start_date) <= now),
                            key=lambda m: _aware(m.start_date), reverse=True)
        else:
            ranked = sorted(pool, key=lambda m: (m.volume_24h_usd, m.liquidity_usd), reverse=True)
        return cls._mix_venues(cls._cap_per_event(ranked))

    async def explore(self, category: str | None = None, sort: str = "trending", limit: int = 24,
                      offset: int = 0) -> tuple[list[Market], int]:
        """One page of live markets for the explore grid, plus the total number of rows for that filter."""
        await self._ensure_loaded()
        pool = self._explorable()
        if category:
            key = normalize_category(category)
            pool = [m for m in pool if m.category == key]
        ranked = self.rank_explore(pool, sort if sort in EXPLORE_SORTS else "trending")
        offset, limit = max(offset, 0), max(1, min(limit, 100))
        return ranked[offset : offset + limit], len(ranked)

    async def categories(self) -> list[dict]:
        """[{key, label, count}]: every key, in display order; count = rows /explore lists for that category with
        the default sort (so the counts add up to the unfiltered total)."""
        await self._ensure_loaded()
        counts = dict.fromkeys(CATEGORY_KEYS, 0)
        for m in self.rank_explore(self._explorable(), "trending"):
            counts[normalize_category(m.category)] += 1
        return [{"key": k, "label": CATEGORY_LABELS[k], "count": counts[k]} for k in CATEGORY_KEYS]

    async def _fetch_extra(self, market_id: str) -> Market | None:
        """A market the loaded pages miss (low recent volume, deep in an event), straight from its venue."""
        hit = self._extra.get(market_id)
        if hit and time.monotonic() - hit[0] < (EXTRA_TTL_S if hit[1] else EXTRA_MISS_TTL_S):
            return hit[1]
        venue, _, native = market_id.partition(":")
        provider = self.providers.get(venue)
        fetch_one = getattr(provider, "fetch_one", None)
        if fetch_one is None or not native:
            return None
        task = self._extra_tasks.get(market_id)
        if task is None:  # concurrent lookups of one id share a single venue call
            task = asyncio.ensure_future(fetch_one(native))
            self._extra_tasks[market_id] = task
        try:
            m = await asyncio.wait_for(asyncio.shield(task), EXTRA_TIMEOUT_S)
        except Exception:  # noqa: BLE001 - timeouts and venue errors read as "not found" for now
            return None
        finally:
            if task.done():
                self._extra_tasks.pop(market_id, None)
        if m is not None:
            m = self._normalize(m)
            if venue == "polymarket":
                await self.jupiter.lookup(native)  # tradable on Solana? the Jupiter listing is partial
            m = self._with_tradable(m)
        self._extra[market_id] = (time.monotonic(), m)
        return m

    async def get(self, market_id: str) -> Market | None:
        await self._ensure_loaded()
        m = self._by_id.get(market_id)
        if m is None:
            return await self._fetch_extra(market_id)
        hit = self._quotes.get(market_id)
        if hit and time.monotonic() - hit[0] < QUOTE_TTL_S:
            return hit[1]
        provider = self.providers.get(m.venue)
        fresh = None
        if provider:
            try:
                fresh = await asyncio.wait_for(provider.quote(m), 3.0)
            except Exception:  # noqa: BLE001 - live quote is an optional refinement
                fresh = None
        out = fresh or m
        self._quotes[market_id] = (time.monotonic(), out)
        return out

    def get_cached(self, market_id: str) -> Market | None:
        """Indexed (or already fetched on demand) market without a network round trip (None when unknown)."""
        m = self._by_id.get(market_id)
        if m is None and (hit := self._extra.get(market_id)):
            m = hit[1]
        return m

    async def history(self, market_id: str, interval: str = "1w") -> list[PricePoint]:
        venue, _, native = market_id.partition(":")
        provider = self.providers.get(venue)
        if provider is None or not native:
            return []

        async def fetch():
            try:
                pts = await provider.history(native, interval)
            except (httpx.HTTPError, ValueError) as exc:
                log.info("history %s failed: %s", market_id, exc)
                return None
            return [p.model_dump() for p in pts]

        rows = await cached(f"mhist:{market_id}:{interval}", 120, fetch) or []
        return [PricePoint(**r) for r in rows]

    async def all_markets(self) -> list[Market]:
        """Every indexed market that has not ended (a snapshot served after a failed ingest can hold expired ones)."""
        await self._ensure_loaded()
        now = datetime.now(UTC)
        return [m for m in self._markets if not is_expired(m, now)]
