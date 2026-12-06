"""Holding / thesis -> relevant prediction markets (methodology section 2).

Three retrievers, fused by Reciprocal Rank Fusion (k = 60):
  1. factor graph  market -> detected factor (data/factors.yaml) -> holding sensitivity prior (weight 1.5)
  2. BM25          container.market_index.search(name + ticker + aliases)                (weight 1.0)
  3. embeddings    cosine between the query and the candidate pool, when an embedder is available (1.0)
then an optional cross-encoder rerank (container.reranker) for lexical-only candidates and free text.

relevance = 0.3 * RRF_norm + 0.5 * factor_strength + 0.2 * entity_exact  (blended 60/40 with rerank when present).
Every link carries a factor id and a one-line rationale.
"""
from __future__ import annotations

import asyncio
import logging
import math
import re
import time
import weakref
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.domain.models import Holding, Market
from app.providers.prices.xstocks import xstock_underlying
from app.services.market_quality import is_live, liquidity_score

log = logging.getLogger(__name__)

FACTORS_PATH = Path(__file__).resolve().parents[2] / "data" / "factors.yaml"
RRF_K = 60
W_FACTOR, W_BM25, W_DENSE = 1.5, 1.0, 1.0
MIN_RELEVANCE = 0.2
FACTOR_RANK_PER_FACTOR = 8
MATCH_FRESH_S = 600.0  # a holding's market links are reused across sessions; prices are re-read on every use
MATCH_STALE_S = 6 * 3600.0  # older links are served while a background pass recomputes them

_PRICE_PATTERN = re.compile(
    r"(\$\s?\d[\d,.]*\s?k?\b(?!\s?(?:b|bn|m|mm|t|tn|billion|million|trillion)\b))"
    r"|(\b\d{1,3}(?:,\d{3})+\b(?!\s?(?:b|bn|m|billion|million|trillion)\b))"
    r"|(\b\d+(?:\.\d+)?k\b)|[↑↓]|\bprice\b|\bhit\b|\bclose (?:above|below)\b",
    re.IGNORECASE,
)
_PRICE_EXCLUDE = re.compile(
    r"\b(etf|etfs|reserve|market cap|inflows?|outflows?|treasury|dominance|holdings|largest|flip|flips|"
    r"tariffs?|fee|fees|fund)\b", re.IGNORECASE)
_UP_PRICE = re.compile(r"\b(above|over|exceed|exceeds|reach|reaches|hit|hits|higher than|greater than|at least|"
                       r"all[- ]time high|ath|surpass|top)\b|>|≥", re.IGNORECASE)
_DOWN_PRICE = re.compile(r"\b(below|under|dip|dips|drop|drops|fall|falls|lower than|less than|crash|crashes|"
                         r"sink|plunge)\b|<|≤", re.IGNORECASE)


def _norm_text(market: Market) -> str:
    return market.question or ""


def _term_regex(term: str) -> str:
    esc = re.escape(term.lower())
    if len(term) >= 6 and term[-1].isalpha():
        suffix = r"\w*"
    elif term[-1].isalpha():
        suffix = r"(?:s|es|ed|d|ing)?"
    else:
        suffix = ""
    lead = r"(?<!\w)" if term[0].isalnum() else ""
    tail = r"(?!\w)" if term[-1].isalnum() else ""
    return lead + esc + suffix + tail


def _phrase_union(terms: list[str]) -> re.Pattern[str] | None:
    if not terms:
        return None
    parts = sorted({_term_regex(t) for t in terms}, key=len, reverse=True)
    return re.compile("|".join(parts), re.IGNORECASE)


@dataclass(frozen=True)
class TickerProfile:
    symbol: str
    name: str
    asset_class: str
    sector: str | None
    sectors: dict[str, float]
    beta: float
    crypto_beta: float
    vol: float
    premium: float
    aliases: tuple[str, ...]
    proxy: str | None
    known: bool

    @property
    def underlying(self) -> str:
        return self.proxy or self.symbol


@dataclass
class FactorHit:
    factor: str
    confidence: float
    polarity: int  # +1: YES = factor up, -1: YES = factor down, 0: unknown
    polarity_conf: float
    terms: list[str] = field(default_factory=list)
    from_tags: bool = False  # detected from venue tags only, not from the question text


@dataclass
class Factor:
    id: str
    label: str
    kind: str
    raw: dict[str, Any]
    keyword_re: re.Pattern[str] | None
    regexes: list[re.Pattern[str]]
    tags: set[str]
    up_re: re.Pattern[str] | None
    down_re: re.Pattern[str] | None
    up_regex: list[re.Pattern[str]]
    down_regex: list[re.Pattern[str]]
    require: list[re.Pattern[str]]
    exclude: list[re.Pattern[str]]
    narrow: list[tuple[re.Pattern[str], float]]
    default_polarity: int
    entity_multiplier: float
    underlying: str | None

    @property
    def exposures(self) -> dict[str, Any]:
        return self.raw.get("exposures") or {}

    def mechanism(self, polarity: int) -> str:
        key = "mechanism_down" if polarity < 0 else "mechanism_up"
        return str(self.raw.get(key) or self.raw.get("mechanism_up") or self.label)


def trailing_record(symbol: str) -> tuple[float, float, float] | None:
    """(mean annual return, annual vol, years) from the model pack's trailing_returns; None when absent."""
    from app.services import quant

    pack = quant.get_pack()
    rows = (((pack.raw if pack is not None else {}).get("trailing_returns") or {}).get("tickers") or {})
    r = rows.get(symbol)
    try:
        return (float(r["mean"]), float(r["vol"]), float(r["years"])) if r else None
    except (KeyError, TypeError, ValueError):
        return None


class FactorGraph:
    """Curated factor taxonomy + ticker table. Pure, no I/O after load; safe to share across requests."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self.asset_classes: dict[str, dict[str, float]] = data.get("asset_classes", {})
        self.expected_returns: dict[str, float] = data.get("expected_returns", {})
        self.sector_betas: dict[str, float] = data.get("sector_betas", {})
        self.loadings: dict[str, dict[str, float]] = data.get("loadings", {})
        self.tickers: dict[str, dict[str, Any]] = {k.upper(): v for k, v in (data.get("tickers") or {}).items()}
        self.phoenix_proxies: dict[str, str] = data.get("phoenix_proxies", {})
        lex = data.get("lexicon") or {}
        self.pos_re = _phrase_union(lex.get("positive", []))
        self.neg_re = _phrase_union(lex.get("negative", []))
        self.negation = [re.compile(p, re.IGNORECASE) for p in lex.get("negation", [])]
        self.factors: dict[str, Factor] = {fid: self._compile(fid, f) for fid, f in (data.get("factors") or {}).items()}
        self._detect_cache: dict[tuple[str, str], list[FactorHit]] = {}
        self._entity_cache: dict[str, re.Pattern[str] | None] = {}
        self._profile_cache: dict[tuple[str, str, str], TickerProfile] = {}

    # ---------------------------------------------------------------- loading
    @classmethod
    def load(cls, path: Path = FACTORS_PATH) -> FactorGraph:
        with open(path, encoding="utf-8") as fh:
            return cls(yaml.safe_load(fh))

    def _compile(self, fid: str, f: dict[str, Any]) -> Factor:
        kws = [str(k) for k in f.get("keywords", [])]
        kind = str(f.get("kind", "macro"))
        underlying = f.get("underlying")
        if kind == "company" and not underlying:
            tick = (f.get("exposures") or {}).get("tickers") or {}
            underlying = max(tick, key=lambda t: abs(tick[t])) if tick else None
        return Factor(
            id=fid,
            label=str(f.get("label", fid)),
            kind=kind,
            raw=f,
            keyword_re=_phrase_union(kws) if kws else None,
            regexes=[re.compile(r, re.IGNORECASE) for r in f.get("regex", [])],
            tags={str(t).lower() for t in f.get("tags", [])},
            up_re=_phrase_union([str(t) for t in f.get("up", [])]),
            down_re=_phrase_union([str(t) for t in f.get("down", [])]),
            up_regex=[re.compile(r, re.IGNORECASE) for r in f.get("up_regex", [])],
            down_regex=[re.compile(r, re.IGNORECASE) for r in f.get("down_regex", [])],
            require=[re.compile(r, re.IGNORECASE) for r in f.get("require", [])],
            exclude=[re.compile(r, re.IGNORECASE) for r in f.get("exclude", [])],
            narrow=[(re.compile(str(n["regex"]), re.IGNORECASE), float(n.get("scale", 0.5))) for n in f.get("narrow", [])],
            default_polarity=int(f.get("default_polarity", 1)),
            entity_multiplier=float(f.get("entity_multiplier", 1.8)),
            underlying=str(underlying).upper() if underlying else None,
        )

    # ---------------------------------------------------------------- tickers
    @staticmethod
    def normalize_symbol(symbol: str) -> str:
        s = (symbol or "").strip()
        s = s.split("_")[0]
        if len(s) > 2 and s.endswith("l") and s[:-1].isupper():  # Trading 212 LSE suffix, e.g. VWRLl
            s = s[:-1]
        s = s.upper().lstrip("$")
        return s

    def profile(self, holding: Holding) -> TickerProfile:
        key = (holding.symbol, holding.asset_class, holding.name)
        cached = self._profile_cache.get(key)
        if cached:
            return cached
        sym = self.normalize_symbol(holding.symbol)
        row = self.tickers.get(sym)
        if row is None and "." in sym:
            sym = sym.split(".")[0]
            row = self.tickers.get(sym)
        if row is None and holding.asset_class in ("equity", "etf") and len(sym) > 2 and sym.endswith("X"):
            base = xstock_underlying(holding.symbol) or sym[:-1]  # xStock on Solana (NVDAx): the share itself
            if base in self.tickers:
                sym, row = base, self.tickers[base]
        known = row is not None
        row = row or {}
        cls_name = str(row.get("class") or holding.asset_class or "other")
        if holding.asset_class in ("stablecoin", "cash"):
            cls_name = holding.asset_class
        defaults = self.asset_classes.get(cls_name, self.asset_classes.get("other", {}))
        sector = row.get("sector")
        if sector is None:
            sector = {"crypto": "crypto_alt", "stablecoin": "stablecoin", "cash": "cash"}.get(cls_name)
        crypto_default = 1.6 if cls_name == "crypto" and not known else defaults.get("crypto_beta", 0.0)
        vol_default = 0.95 if cls_name == "crypto" and not known else defaults.get("vol", 0.25)
        aliases = tuple(dict.fromkeys([*(row.get("aliases") or []), *([holding.name] if holding.name else []),
                                        *([row["name"]] if row.get("name") else [])]))
        beta = float(row.get("beta", defaults.get("beta", 1.0)))
        crypto_beta = float(row.get("crypto_beta", crypto_default))
        prof = TickerProfile(
            symbol=sym,
            name=str(row.get("name") or holding.name or sym),
            asset_class=cls_name,
            sector=sector,
            sectors=dict(row.get("sectors") or {}),
            beta=beta,
            crypto_beta=crypto_beta,
            vol=float(row.get("vol", vol_default)),
            premium=self.expected_return(cls_name, beta, crypto_beta, defaults,
                                         trailing_symbol=str(row.get("proxy") or sym).upper() if known else None),
            aliases=tuple(a for a in aliases if a and len(a) >= 3),
            proxy=str(row["proxy"]).upper() if row.get("proxy") else None,
            known=known,
        )
        self._profile_cache[key] = prof
        return prof

    def expected_return(self, cls_name: str, beta: float, crypto_beta: float, defaults: dict,
                        trailing_symbol: str | None = None) -> float:
        """Annual expected return (the simulation's mu). Risky holdings: a CAPM-style prior (the cash rate plus the
        holding's own market beta x the equity risk premium plus its crypto beta x the crypto premium), blended with
        its own recent track record when the model pack has one (trailing_returns: mean annual return, vol, years):
        precision-weighted shrinkage, weight on the record = tau^2 / (tau^2 + vol^2 / years), so a long, steady record
        (S&P 500) counts a lot and a short, wild one (a meme coin) barely moves the prior. Capped at `max`
        (factors.yaml expected_returns). Cash, stablecoins and a graph without that section: the class premium."""
        er = self.expected_returns
        if cls_name in ("cash", "stablecoin") or not er:
            return float(defaults.get("premium", 0.04))
        mu = (float(er.get("risk_free", 0.035)) + max(beta, 0.0) * float(er.get("equity_premium", 0.05))
              + max(crypto_beta, 0.0) * float(er.get("crypto_premium", 0.07)))
        rec = trailing_record(trailing_symbol) if trailing_symbol else None
        if rec is not None:
            mean, vol, years = rec
            tau = float(er.get("tau_crypto" if cls_name == "crypto" else "tau_equity", 0.06))
            se2 = (vol * vol) / max(years, 0.5)
            w = tau * tau / (tau * tau + se2) if se2 > 0 else 0.0
            mu += w * (mean - mu)
        return float(min(max(mu, float(er.get("min", 0.0))), float(er.get("max", 0.18))))

    def profile_for_symbol(self, symbol: str) -> TickerProfile:
        sym = self.normalize_symbol(symbol)
        row = self.tickers.get(sym) or {}
        cls_name = str(row.get("class", "equity"))
        fake = Holding(id=f"synthetic:{sym}", account_id="synthetic", symbol=sym, name=str(row.get("name", sym)),
                       asset_class=cls_name, quantity=0, price_usd=0, value_usd=0, source="manual")
        return self.profile(fake)

    def entity_pattern(self, prof: TickerProfile) -> re.Pattern[str] | None:
        if prof.symbol in self._entity_cache:
            return self._entity_cache[prof.symbol]
        parts: list[str] = []
        if len(prof.symbol) >= 3 and prof.asset_class not in ("cash",):
            parts.append(r"(?<![\w$])\$?" + re.escape(prof.symbol) + r"(?!\w)")
        alias_parts = [_term_regex(a) for a in prof.aliases if a.upper() != prof.symbol]
        sym_re = re.compile("|".join(parts)) if parts else None  # case-sensitive ticker
        alias_re = re.compile("|".join(alias_parts), re.IGNORECASE) if alias_parts else None

        class _Either:
            def search(self, text: str):
                return (sym_re.search(text) if sym_re else None) or (alias_re.search(text) if alias_re else None)

        pat = _Either() if (sym_re or alias_re) else None
        self._entity_cache[prof.symbol] = pat  # type: ignore[assignment]
        return pat  # type: ignore[return-value]

    def mentions(self, prof: TickerProfile, text: str) -> bool:
        pat = self.entity_pattern(prof)
        return bool(pat and pat.search(text))

    # ---------------------------------------------------------------- detection
    def detect(self, market: Market) -> list[FactorHit]:
        text = _norm_text(market)
        key = (market.id, text)
        hit = self._detect_cache.get(key)
        if hit is not None:
            return hit
        hits = self.detect_text(text, [t.lower() for t in (market.tags or [])])
        if len(self._detect_cache) > 20000:
            self._detect_cache.clear()
        self._detect_cache[key] = hits
        return hits

    def detect_text(self, text: str, tags: list[str] | None = None) -> list[FactorHit]:
        tags_set = set(tags or [])
        hits: list[FactorHit] = []
        price_like = bool(_PRICE_PATTERN.search(text)) and not _PRICE_EXCLUDE.search(text)
        for f in self.factors.values():
            conf, terms, from_tags = 0.0, [], False
            if f.keyword_re is not None:
                found = {m.group(0).lower() for m in f.keyword_re.finditer(text)}
                if found:
                    conf = min(1.0, 0.85 + 0.05 * (len(found) - 1))
                    terms = sorted(found)
            if conf == 0.0 and any(r.search(text) for r in f.regexes):
                conf, terms = 0.8, ["pattern"]
            if conf == 0.0 and f.tags & tags_set:
                conf, terms, from_tags = 0.5, sorted(f.tags & tags_set), True
            if conf == 0.0:
                continue
            if f.require and not any(r.search(text) for r in f.require):
                continue
            if f.exclude and any(r.search(text) for r in f.exclude):
                continue
            if f.kind == "price_level":
                if not price_like or conf < 0.8:
                    continue
                conf = 0.95
            polarity, pconf = self.polarity(f, text, price_like=price_like)
            if from_tags and pconf <= 0.45:  # a category tag gives no direction: no default sign for tag-only reads
                polarity, pconf = 0, 0.0
            hits.append(FactorHit(f.id, conf, polarity, pconf, terms, from_tags))
        # Venue tags describe the category ("economy", "politics"), not the question: a tag-only reading counts only
        # when the text itself names no factor ("US stake in Nvidia" tagged economy is Nvidia news, not a recession).
        if any(not h.from_tags for h in hits):
            hits = [h for h in hits if not h.from_tags]
        # A price-level reading of a company/ticker dominates generic factors for the same text.
        hits.sort(key=lambda h: (h.confidence, self.factors[h.factor].kind in ("price_level", "company")), reverse=True)
        return hits

    def polarity(self, f: Factor, text: str, price_like: bool = False) -> tuple[int, float]:
        low = text.lower()
        if f.kind == "price_level" or (f.kind == "company" and price_like):
            if "↓" in text:
                return -1, 0.95
            if "↑" in text:
                return 1, 0.95
            if _DOWN_PRICE.search(low):
                return -1, 0.9
            if _UP_PRICE.search(low):
                return 1, 0.85
            return 1, 0.5
        if f.kind == "company":
            up_re, down_re = self.pos_re, self.neg_re
        else:
            up_re, down_re = f.up_re, f.down_re
        up = self._count(up_re, low) + sum(1 for r in f.up_regex if r.search(low))
        down = self._count(down_re, low) + sum(1 for r in f.down_regex if r.search(low))
        if up > down:
            pol, conf = 1, 0.8 if down == 0 else 0.55
        elif down > up:
            pol, conf = -1, 0.8 if up == 0 else 0.55
        else:  # company news with no directional wording (e.g. "Will Musk tweet 100 times?") stays unsigned
            pol = f.default_polarity if f.kind != "company" else 0
            conf = 0.45 if pol else 0.0
        if pol and any(n.search(low) for n in self.negation):
            pol, conf = -pol, conf * 0.8
        return pol, conf

    @staticmethod
    def _count(pattern: re.Pattern[str] | None, text: str) -> int:
        return len(pattern.findall(text)) if pattern is not None else 0

    # ---------------------------------------------------------------- sensitivities
    def scale(self, factor_id: str, text: str) -> float:
        """Size multiplier for narrow variants of a factor (a nomination vs the election, an aluminium tariff vs a
        trade war): factors.yaml `narrow: [{regex, scale}]`, smallest matching scale wins."""
        f = self.factors.get(factor_id)
        if f is None or not f.narrow:
            return 1.0
        return min([sc for r, sc in f.narrow if r.search(text or "")] or [1.0])

    def sensitivity(self, factor_id: str, prof: TickerProfile, mentioned: bool = False) -> float:
        """Prior Delta for this holding when the factor resolves 'up' (before polarity, price-level handled in impact)."""
        f = self.factors[factor_id]
        exp = f.exposures
        tickers = {k.upper(): float(v) for k, v in (exp.get("tickers") or {}).items()}
        sectors = {k: float(v) for k, v in (exp.get("sectors") or {}).items()}
        classes = {k: float(v) for k, v in (exp.get("classes") or {}).items()}
        market = float(exp.get("market", 0.0))
        crypto = float(exp.get("crypto", 0.0))
        for sym in (prof.symbol, prof.underlying):
            if sym in tickers:
                return tickers[sym]
        if prof.asset_class in classes:
            base = classes[prof.asset_class]
        elif prof.asset_class in ("stablecoin", "cash"):
            base = 0.0
        elif prof.sectors:
            base = sum(w * self._sector_delta(s, sectors, market, crypto, prof) for s, w in prof.sectors.items())
        elif prof.sector and prof.sector in sectors:
            base = sectors[prof.sector]
        elif prof.asset_class == "crypto" or prof.crypto_beta > 0 and prof.beta == 0:
            base = crypto * prof.crypto_beta
        else:
            base = market * prof.beta + crypto * prof.crypto_beta * 0.5
        if mentioned:
            base *= f.entity_multiplier
        return base

    def _sector_delta(self, sector: str, sectors: dict[str, float], market: float, crypto: float,
                      prof: TickerProfile) -> float:
        if sector in sectors:
            return sectors[sector]
        if sector.startswith("crypto"):
            return crypto * max(prof.crypto_beta, 1.0)
        return market * self.sector_betas.get(sector, 1.0)

    def phoenix_symbol(self, prof: TickerProfile, listed: set[str]) -> str | None:
        for cand in (prof.symbol, prof.underlying):
            if cand in listed:
                return cand
        proxy = self.phoenix_proxies.get(prof.sector or "", self.phoenix_proxies.get("default"))
        if prof.asset_class in ("stablecoin", "cash"):
            return None
        return proxy if proxy in listed else None


@lru_cache(maxsize=1)
def get_factor_graph() -> FactorGraph:
    return FactorGraph.load()


# ===================================================================== retrieval


@dataclass
class MarketMatch:
    market: Market
    relevance: float
    factor: str | None
    factor_conf: float
    polarity: int
    polarity_conf: float
    entity_exact: bool
    sensitivity: float
    rationale: str
    sources: list[str] = field(default_factory=list)


def market_is_live(m: Market, now: datetime | None = None, min_prob: float = 0.01) -> bool:
    """Open, traded and not yet decided (market_quality.is_live). 1% markets stay in: a 1.5% "Fed cuts in March" is
    still a what-if worth modelling (the event list filters near-certain outcomes itself)."""
    return is_live(m, now or datetime.now(UTC), min_prob)


def _liquidity_weight(m: Market) -> float:
    """0.2 for a market nobody trades .. 1.0 for a deep one: obscure niche books rank well below liquid ones."""
    return 0.2 + 0.8 * liquidity_score(m)


def _rrf(lists: dict[str, list[str]], weights: dict[str, float]) -> dict[str, float]:
    scores: dict[str, float] = {}
    for name, ids in lists.items():
        w = weights.get(name, 1.0)
        for rank, mid in enumerate(ids, start=1):
            scores[mid] = scores.get(mid, 0.0) + w / (RRF_K + rank)
    return scores


def _cos(a: list[float], b: list[float]) -> float:
    num = sum(x * y for x, y in zip(a, b))
    da = math.sqrt(sum(x * x for x in a)) or 1.0
    db = math.sqrt(sum(y * y for y in b)) or 1.0
    return num / (da * db)


def _optional(container: Any, attr: str) -> Any:
    try:
        obj = getattr(container, attr)
    except Exception:  # noqa: BLE001 - provider modules are optional / built concurrently
        return None
    try:
        return obj if getattr(obj, "available", False) else None
    except Exception:  # noqa: BLE001
        return None


class MarketMatcher:
    """Retrieval over container.market_index with factor-graph, BM25, embeddings and rerank."""

    def __init__(self, container: Any, graph: FactorGraph | None = None) -> None:
        self.c = container
        self.graph = graph or get_factor_graph()
        self._emb_cache: dict[str, list[float]] = {}
        self._match_cache: dict[tuple, tuple[float, list[MarketMatch]]] = {}
        self._match_inflight: set[tuple] = set()
        self._bg: set[asyncio.Task] = set()

    # ------------------------------------------------------------ helpers
    async def all_markets(self, min_prob: float = 0.01) -> list[Market]:
        try:
            markets = await self.c.market_index.all_markets()
        except Exception:
            log.exception("market_index.all_markets failed")
            return []
        return [m for m in markets if market_is_live(m, min_prob=min_prob)]

    async def _search(self, query: str, limit: int = 20, min_prob: float = 0.01) -> list[Market]:
        try:
            res = await asyncio.wait_for(self.c.market_index.search(query, limit), timeout=4.0)
        except Exception:
            log.warning("market_index.search failed for %r", query, exc_info=True)
            return []
        return [m for m in res if market_is_live(m, min_prob=min_prob)]

    def holding_query(self, prof: TickerProfile) -> str:
        names = [prof.name, *prof.aliases[:3]]
        if len(prof.symbol) >= 3:
            names.append(prof.symbol)
        return " ".join(dict.fromkeys(n for n in names if n))

    async def _dense_rank(self, query: str, pool: list[Market]) -> list[str]:
        emb = _optional(self.c, "embedder")
        if emb is None or not pool:
            return []
        indexed = await self._indexed_dense_rank(query, pool)
        if indexed is not None:
            return indexed
        missing = [m for m in pool if m.id not in self._emb_cache]
        try:
            texts = [query] + [m.question for m in missing]
            vecs = await asyncio.wait_for(emb.embed(texts), timeout=4.0)
        except Exception:
            log.warning("embedder failed", exc_info=True)
            return []
        if not vecs or len(vecs) != len(texts):
            return []
        qv = vecs[0]
        for m, v in zip(missing, vecs[1:]):
            self._emb_cache[m.id] = v
        scored = [(m.id, _cos(qv, self._emb_cache[m.id])) for m in pool if m.id in self._emb_cache]
        scored.sort(key=lambda x: x[1], reverse=True)
        return [mid for mid, s in scored if s > 0.2]

    async def _indexed_dense_rank(self, query: str, pool: list[Market]) -> list[str] | None:
        """Cosine ranking from the vectors the index computed at ingest: one cached query embedding instead of
        embedding the whole pool per request. None when the index has no vectors for most of the pool."""
        idx = self.c.market_index
        vectors, query_vector = getattr(idx, "vectors", None), getattr(idx, "query_vector", None)
        if not callable(vectors) or not callable(query_vector):
            return None
        try:
            known = vectors([m.id for m in pool])
            if len(known) < 0.8 * len(pool):
                return None
            qv = await asyncio.wait_for(query_vector(query), timeout=4.0)
        except Exception:  # noqa: BLE001
            return None
        if qv is None:
            return None
        scored = sorted(((mid, float(v @ qv)) for mid, v in known.items()), key=lambda x: x[1], reverse=True)
        return [mid for mid, s in scored if s > 0.2]

    async def _rerank(self, query: str, pool: list[Market]) -> dict[str, float]:
        rr = _optional(self.c, "reranker")
        if rr is None or not pool:
            return {}
        try:
            res = await asyncio.wait_for(rr.rerank(query, [m.question for m in pool], top_k=len(pool)), timeout=4.0)
        except Exception:
            log.warning("reranker failed", exc_info=True)
            return {}
        if not res:
            return {}
        return {pool[i].id: float(max(0.0, min(1.0, s))) for i, s in res if 0 <= i < len(pool)}

    def _factor_rationale(self, factor_id: str, polarity: int, sens: float, prof: TickerProfile,
                          mentioned: bool) -> str:
        f = self.graph.factors[factor_id]
        direction = sens * (polarity or 1)
        if f.kind == "price_level":
            und = f.underlying or ""
            if prof.underlying == und:
                return f"{f.label}: a direct bet on {prof.name}'s price."
            return f"{f.label}: {prof.name} tends to move with {und}."
        lead = f"Names {prof.name} directly. " if mentioned else ""
        move = "rises" if direction > 0 else "falls"
        return f"{lead}{f.label} -> {prof.name} typically {move} if YES: {f.mechanism(polarity)}."

    # ------------------------------------------------------------ holdings
    @staticmethod
    def _match_key(prof: TickerProfile, cap: int | None) -> tuple:
        return (prof.symbol, prof.name, prof.asset_class, cap)

    async def match_holdings(self, holdings: list[Holding], per_holding: int | None = None,
                             markets: list[Market] | None = None) -> dict[str, list[MarketMatch]]:
        """Links per holding. Matching depends on the holding, not the session: links computed for one portfolio are
        reused by every portfolio holding the same asset (re-pointed at the current market objects, so prices are
        fresh). Links older than MATCH_FRESH_S are served while a background pass recomputes them."""
        use_cache = markets is None
        markets = markets if markets is not None else await self.all_markets()
        profiles = {h.id: self.graph.profile(h) for h in holdings}
        now = time.monotonic()
        by_id: dict[str, Market] | None = None
        out: dict[str, list[MarketMatch]] = {}
        todo: list[Holding] = []
        stale: list[Holding] = []
        for h in holdings:
            hit = self._match_cache.get(self._match_key(profiles[h.id], per_holding)) if use_cache else None
            if hit is None or now - hit[0] >= MATCH_STALE_S:
                todo.append(h)
                continue
            by_id = by_id if by_id is not None else {m.id: m for m in markets}
            out[h.id] = [replace(mm, market=by_id[mm.market.id]) for mm in hit[1] if mm.market.id in by_id]
            if now - hit[0] >= MATCH_FRESH_S:
                stale.append(h)
        if todo:
            out.update(await self._compute_matches(todo, profiles, markets, per_holding, store=use_cache))
        if stale:
            self._refresh_matches(stale, profiles, per_holding)
        return out

    async def _compute_matches(self, holdings: list[Holding], profiles: dict[str, TickerProfile],
                               markets: list[Market], cap: int | None, store: bool) -> dict[str, list[MarketMatch]]:
        detected = [(m, self.graph.detect(m)) for m in markets]
        bm25_lists = await asyncio.gather(*(self._search(self.holding_query(profiles[h.id]), 15) for h in holdings))
        results = await asyncio.gather(*(self._match_one(h, profiles[h.id], detected, bm25, cap)
                                         for h, bm25 in zip(holdings, bm25_lists)))
        out = {h.id: res for h, res in zip(holdings, results)}
        if store:
            if len(self._match_cache) > 500:
                self._match_cache.clear()
            stamp = time.monotonic()
            for h in holdings:
                self._match_cache[self._match_key(profiles[h.id], cap)] = (stamp, out[h.id])
        return out

    def _refresh_matches(self, holdings: list[Holding], profiles: dict[str, TickerProfile], cap: int | None) -> None:
        keys = {self._match_key(profiles[h.id], cap) for h in holdings}
        if keys & self._match_inflight:
            return
        self._match_inflight |= keys

        async def run() -> None:
            try:
                await self._compute_matches(holdings, profiles, await self.all_markets(), cap, store=True)
            except Exception:
                log.exception("background match refresh failed")
            finally:
                self._match_inflight -= keys

        task = asyncio.create_task(run())
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    async def _match_one(self, h: Holding, prof: TickerProfile, detected: list[tuple[Market, list[FactorHit]]],
                         bm25: list[Market], cap: int | None) -> list[MarketMatch]:
        by_id: dict[str, Market] = {}
        factor_info: dict[str, tuple[FactorHit, float, float, bool]] = {}
        for m, hits in detected:
            mentioned = self.graph.mentions(prof, m.question)
            best: tuple[FactorHit, float, float, bool] | None = None
            for hit in hits:
                f = self.graph.factors[hit.factor]
                if f.kind == "price_level":
                    sens = self._price_level_link(f, prof)
                else:
                    sens = self.graph.sensitivity(hit.factor, prof, mentioned) * self.graph.scale(hit.factor, m.question)
                if hit.polarity == 0 and f.kind != "price_level":
                    sens = sens * 0.5
                if abs(sens) < 0.004:
                    continue
                strength = hit.confidence * min(1.0, abs(sens) / 0.06) ** 0.5 * _liquidity_weight(m)
                if best is None or strength > best[1]:
                    best = (hit, strength, sens, mentioned)
            if best is not None:
                by_id[m.id] = m
                factor_info[m.id] = best
        factor_rank: list[str] = []
        per_factor: dict[str, int] = {}
        for mid in sorted(factor_info, key=lambda mid: factor_info[mid][1], reverse=True):
            fid = factor_info[mid][0].factor  # a deep price ladder must not crowd out recession / Fed / CPI markets
            if per_factor.get(fid, 0) >= FACTOR_RANK_PER_FACTOR:
                continue
            per_factor[fid] = per_factor.get(fid, 0) + 1
            factor_rank.append(mid)
            if len(factor_rank) >= 60:
                break
        bm25_ids: list[str] = []
        for m in bm25:
            by_id.setdefault(m.id, m)
            bm25_ids.append(m.id)
        lists = {"factor": factor_rank, "bm25": bm25_ids}
        weights = {"factor": W_FACTOR, "bm25": W_BM25}
        fused = _rrf(lists, weights)
        max_rrf = sum(weights[name] / (RRF_K + 1) for name, ids in lists.items() if ids) or 1.0

        lexical_only = [by_id[mid] for mid in bm25_ids if mid not in factor_info]
        rerank = await self._rerank(f"{prof.name} ({prof.symbol}) stock or token price", lexical_only)

        matches: list[MarketMatch] = []
        for mid, score in fused.items():
            m = by_id[mid]
            rrf_norm = min(1.0, score / max_rrf)
            if mid in factor_info:
                hit, strength, sens, mentioned = factor_info[mid]
                factor_id, fconf, pol, pconf = hit.factor, hit.confidence, hit.polarity, hit.polarity_conf
                rationale = self._factor_rationale(factor_id, pol, sens, prof, mentioned)
            else:
                mentioned = self.graph.mentions(prof, m.question)
                strength, sens, factor_id, fconf, pol, pconf = 0.0, 0.0, None, 0.0, 0, 0.0
                rationale = f"Mentions {prof.name} directly." if mentioned else f"Text match for {prof.name}."
            rel = 0.3 * rrf_norm + 0.5 * min(1.0, strength) + 0.2 * (1.0 if mentioned else 0.0)
            if mid in rerank:
                rel = 0.6 * rel + 0.4 * rerank[mid]
            if factor_id is None and not mentioned and rerank.get(mid, 0.0) < 0.5:
                continue
            if rel < MIN_RELEVANCE:
                continue
            sources = [name for name, ids in lists.items() if mid in ids] + (["rerank"] if mid in rerank else [])
            matches.append(MarketMatch(m, round(min(1.0, rel), 3), factor_id, fconf, pol, pconf, mentioned, sens,
                                       rationale, sources))
        matches.sort(key=lambda x: x.relevance, reverse=True)
        return matches[:cap] if cap else matches

    def _price_level_link(self, f: Factor, prof: TickerProfile) -> float:
        """Correlation-style link of a holding to a price-level market's underlying (sign +: moves with it)."""
        und = f.underlying or ""
        if prof.underlying == und or prof.symbol == und:
            return 1.0
        if prof.asset_class in ("stablecoin", "cash"):
            return 0.0
        spill = {k: float(v) for k, v in (f.raw.get("spill") or {}).items()}
        for key in (prof.sector or "", prof.asset_class, "crypto" if prof.crypto_beta > 0 else ""):
            if key and key in spill:
                return spill[key]
        return 0.0

    # ------------------------------------------------------------ free text (beliefs)
    async def match_text(self, text: str, limit: int = 8, extra_terms: list[str] | None = None,
                         min_prob: float = 0.01) -> list[MarketMatch]:
        """Free text -> markets. Beliefs pass a tiny min_prob: "BTC hits $150k this year" at 0.5% is an answer."""
        query = " ".join([text, *(extra_terms or [])])
        markets = await self.all_markets(min_prob)
        text_hits = {h.factor: h for h in self.graph.detect_text(query)}
        bm25 = await self._search(query, 25, min_prob)
        by_id: dict[str, Market] = {m.id: m for m in bm25}
        factor_scores: dict[str, tuple[FactorHit, float]] = {}
        if text_hits:
            for m in markets:
                for hit in self.graph.detect(m):
                    th = text_hits.get(hit.factor)
                    if th is None:
                        continue
                    score = hit.confidence * th.confidence * _liquidity_weight(m)
                    if m.id not in factor_scores or score > factor_scores[m.id][1]:
                        factor_scores[m.id] = (hit, score)
                        by_id[m.id] = m
        factor_rank = sorted(factor_scores, key=lambda mid: factor_scores[mid][1], reverse=True)[:40]
        lists = {"factor": factor_rank, "bm25": [m.id for m in bm25]}
        pool_ids = list(dict.fromkeys(lists["bm25"] + factor_rank))[:60]
        pool = [by_id[mid] for mid in pool_ids]
        dense = await self._dense_rank(query, pool)
        if dense:
            lists["dense"] = dense
        weights = {"factor": W_FACTOR, "bm25": W_BM25, "dense": W_DENSE}
        fused = _rrf(lists, weights)
        max_rrf = sum(weights[name] / (RRF_K + 1) for name, ids in lists.items() if ids) or 1.0
        top = sorted(fused, key=fused.get, reverse=True)[:30]  # type: ignore[arg-type]
        rerank = await self._rerank(text, [by_id[mid] for mid in top])
        matches: list[MarketMatch] = []
        query_words = {w for w in re.findall(r"[a-z]{4,}", text.lower())}
        for mid in top:
            m = by_id[mid]
            rrf_norm = min(1.0, fused[mid] / max_rrf)
            hit_score = factor_scores.get(mid)
            overlap = len(query_words & set(re.findall(r"[a-z]{4,}", m.question.lower()))) / max(1, len(query_words))
            rel = 0.45 * rrf_norm + 0.3 * (hit_score[1] if hit_score else 0.0) + 0.25 * min(1.0, overlap * 2)
            if rerank:
                rel = 0.5 * rel + 0.5 * rerank.get(mid, 0.0)
            if rel < MIN_RELEVANCE:
                continue
            hit = hit_score[0] if hit_score else None
            f = self.graph.factors.get(hit.factor) if hit else None
            rationale = f"{f.label}: {f.mechanism(hit.polarity)}." if f and hit else "Closest text match."
            matches.append(MarketMatch(m, round(min(1.0, rel), 3), hit.factor if hit else None,
                                       hit.confidence if hit else 0.0, hit.polarity if hit else 0,
                                       hit.polarity_conf if hit else 0.0, False, 0.0, rationale,
                                       [n for n, ids in lists.items() if mid in ids]))
        matches.sort(key=lambda x: x.relevance, reverse=True)
        return matches[:limit]


_matchers: weakref.WeakKeyDictionary[Any, MarketMatcher] = weakref.WeakKeyDictionary()


def get_matcher(container: Any) -> MarketMatcher:
    """One matcher (and embedding cache) per container."""
    try:
        m = _matchers.get(container)
    except TypeError:
        return MarketMatcher(container)
    if m is None:
        m = MarketMatcher(container)
        _matchers[container] = m
    return m
