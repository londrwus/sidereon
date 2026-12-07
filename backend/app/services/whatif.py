"""What-if reader for Future: free text ("I think there will be a war in Europe") -> the closest live markets and the
outcome of each that is the user's world. Built for latency, not bet sizing (that is belief.py, Ask's flow):

    t=0     match the user's own words            | fast LLM: restated claim + 2-3 market-style queries (no thinking)
    t~1s    match each LLM query, merge by relevance (max), at most 2 outcomes per event
    t~2s    fast LLM judge on the top candidates: relevance to the claim and the side (YES / NO) that is the user's world
    fallback rules: matcher relevance, side by negation parity; the closest markets are always returned, never nothing
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from app.core.cache import cached
from app.domain.models import Market, WhatIfMarket, WhatIfResult
from app.services.belief import parse_rules
from app.services.matching import MarketMatch, _optional, get_matcher
from app.services.outcomes import event_key

log = logging.getLogger(__name__)

TTL = 600  # prices move; the reading of the words does not
LLM_TTL = 6 * 3600
QUERY_WAIT = 2.5
JUDGE_WAIT = 3.0
MAX_CANDIDATES = 10
MAX_RESULTS = 5
KEEP = 0.35  # judged relevance below this: shown only when nothing better exists ("closest markets")

_QUERY_SYSTEM = (
    "A retail investor types a 'what if' belief about the world. Prediction markets (Polymarket, Kalshi) list "
    "concrete, resolvable questions, so vague beliefs must be mapped to the concrete actors and events markets would "
    "list. Return JSON {\"claim\": the belief restated as a clear falsifiable claim (<= 15 words, fix typos and "
    "grammar), \"queries\": 2-3 short keyword queries (<= 6 words each) naming those concrete events, most direct "
    "first}. Examples: 'war in Europe' -> [\"Russia NATO military clash\", \"Russia invade EU country\", \"Russia "
    "Ukraine war escalation\"]; 'AI bubble pops' -> [\"Nvidia stock crash\", \"AI bubble burst\", \"Nasdaq "
    "correction\"]; 'Trump fires Powell' -> [\"Powell removed Fed chair\", \"Fed chair out\"]."
)
_JUDGE_SYSTEM = (
    "You map a retail investor's belief onto prediction markets. Do NOT forecast: the belief may be unlikely; "
    "assume it comes true and read each question literally. For each market answer \"yes_means\": if this market "
    "resolves YES, is the belief then \"true\" (YES is the investor's world), \"false\" (YES contradicts the belief, so "
    "NO is the investor's world) or \"unrelated\"? Thresholds: if the belief is BTC reaching $200k, \"above $199,999\" "
    "is true, \"reach $90k\" is true (implied), \"dip to $30k\" is unrelated. A 'hold rates' outcome is false for a "
    "belief in a cut. Also give \"r\" relevance 0..1: how directly the question tests the belief (1 = same event, 0.6 "
    "= concrete event that mostly settles it or is its main driver, 0.3 = same topic only, 0 = unrelated). "
    "Return JSON {\"items\": [{\"i\": int, \"yes_means\": \"true\"|\"false\"|\"unrelated\", \"r\": number}]}."
)
_NEG = re.compile(r"\b(no|not|never|won'?t|wont|without|avoid|avoids|fails?|isn'?t|aren'?t|doesn'?t|don'?t)\b", re.IGNORECASE)


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s$%.,'-]", " ", text.lower()).split())


def _rule_side(claim: str, question: str) -> str:
    return "no" if (len(_NEG.findall(claim)) % 2) != (len(_NEG.findall(question)) % 2) else "yes"


class WhatIfReader:
    def __init__(self, container: Any) -> None:
        self.c = container
        self.matcher = get_matcher(container)

    @property
    def _llm(self) -> Any:
        llm = _optional(self.c, "llm")
        return llm if llm is not None and callable(getattr(llm, "complete_json_fast", None)) else None

    async def read(self, text: str) -> WhatIfResult:
        text = (text or "").strip()
        key = "whatif:v2:" + hashlib.sha1(_norm(text).encode()).hexdigest()[:20]
        hit = await cached(key, TTL, lambda: self._read(text))
        return WhatIfResult.model_validate(hit)

    async def _read(self, text: str) -> dict:
        t0 = time.perf_counter()
        rules = parse_rules(text)
        own = asyncio.create_task(self._match(rules.claim))
        claim, queries = rules.claim, []
        rewrite = await self._rewrite(text)
        if rewrite:
            claim, queries = rewrite
        t1 = time.perf_counter()
        results = await asyncio.gather(own, *(self._match(q) for q in queries))
        t2 = time.perf_counter()
        best: dict[str, MarketMatch] = {}
        for i, found in enumerate(results):
            for rank, mm in enumerate(found):
                # the LLM's most direct query is usually sharper than the user's own words; later ones a bit less
                rel = mm.relevance * (1.0 if i == 0 else (1.03 if i == 1 else 0.97)) - 0.004 * rank
                if mm.market.id not in best or rel > best[mm.market.id].relevance:
                    best[mm.market.id] = replace(mm, relevance=rel)
        ranked = sorted(best.values(), key=lambda x: x.relevance, reverse=True)
        per_event: dict[str, int] = {}
        cands: list[MarketMatch] = []
        for mm in ranked:
            k = event_key(mm.market)
            if per_event.get(k, 0) >= 2:
                continue
            per_event[k] = per_event.get(k, 0) + 1
            cands.append(mm)
            if len(cands) >= MAX_CANDIDATES:
                break
        if not cands:
            return WhatIfResult(claim=claim, markets=[], close=False).model_dump(mode="json")
        judged = await self._judge(claim, [mm.market for mm in cands])
        t3 = time.perf_counter()
        log.info("whatif %r: rewrite %.2fs, match %.2fs, judge %.2fs", text[:40], t1 - t0, t2 - t1, t3 - t2)
        rows: list[tuple[float, MarketMatch, str, int]] = []  # score, match, side, tier (2 tests it, 1 related, 0 topic)
        for mm in cands:
            r, side = judged.get(mm.market.id, (None, ""))
            if r is not None and side:
                rows.append((0.75 * r + 0.25 * min(1.0, mm.relevance), mm, side, 2 if r >= 0.5 else 1))
            elif r is not None:  # judged unrelated: only the topic is shared
                rows.append((0.5 * r + 0.2 * min(1.0, mm.relevance), mm, _rule_side(claim, mm.market.question), 0))
            else:  # no judge (slow / offline): the matcher's word
                rel = min(1.0, mm.relevance)
                rows.append((0.8 * rel, mm, _rule_side(claim, mm.market.question), 2 if rel >= 0.6 else 0))
        rows.sort(key=lambda x: x[0], reverse=True)
        direct = [x for x in rows if x[3] == 2 or (x[3] == 1 and x[0] >= KEEP)] if any(x[3] == 2 for x in rows) else []
        close = bool(direct)
        picked = [(sc, mm, side) for sc, mm, side, _ in (direct or rows[:3])[:MAX_RESULTS]]
        return WhatIfResult(
            claim=claim,
            close=close,
            markets=[WhatIfMarket(market=mm.market, side=side, relevance=round(min(1.0, max(0.0, s)), 3))  # type: ignore[arg-type]
                     for s, mm, side in picked],
        ).model_dump(mode="json")

    async def _match(self, query: str) -> list[MarketMatch]:
        try:
            return await self.matcher.match_text(query, limit=8, min_prob=0.002)
        except Exception:
            log.warning("whatif: match failed for %r", query, exc_info=True)
            return []

    async def _rewrite(self, text: str) -> tuple[str, list[str]] | None:
        llm = self._llm
        if llm is None:
            return None
        key = "whatif:q:v1:" + hashlib.sha1(_norm(text).encode()).hexdigest()[:20]
        try:
            res = await asyncio.wait_for(cached(key, LLM_TTL, lambda: llm.complete_json_fast(_QUERY_SYSTEM, text, 200)),
                                         timeout=QUERY_WAIT)
        except Exception:  # noqa: BLE001 - slow: the user's own words are already being matched
            return None
        if not isinstance(res, dict):
            return None
        qs = [str(q).strip()[:80] for q in (res.get("queries") or []) if str(q).strip()][:3]
        claim = str(res.get("claim") or "").strip()[:160]
        return (claim or text), qs

    async def _judge(self, claim: str, markets: list[Market]) -> dict[str, tuple[float, str]]:
        llm = self._llm
        if llm is None:
            return {}
        rows = [{"i": i, "q": m.question, **({"event": m.event_title} if m.event_title and m.event_title != m.question else {})}
                for i, m in enumerate(markets)]
        payload = json.dumps({"belief": claim, "today": datetime.now(UTC).date().isoformat(), "markets": rows})
        key = "whatif:j:v2:" + hashlib.sha1(payload.encode()).hexdigest()[:20]
        try:
            res = await asyncio.wait_for(
                cached(key, LLM_TTL, lambda: llm.complete_json_fast(_JUDGE_SYSTEM, payload, 60 + 25 * len(markets))),
                timeout=JUDGE_WAIT)
        except Exception:  # noqa: BLE001
            return {}
        if isinstance(res, dict):
            res = res.get("items") or next((v for v in res.values() if isinstance(v, list)), None)
        out: dict[str, tuple[float, str]] = {}
        for row in res or []:
            try:
                i, means = int(row["i"]), str(row.get("yes_means", "")).lower()
                r = min(1.0, max(0.0, float(row.get("r", 0.0))))
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= i < len(markets) and means in ("true", "false", "unrelated"):
                # "unrelated": no side of it is the belief, only the topic is shared
                out[markets[i].id] = (min(r, 0.25), "") if means == "unrelated" else (r, "yes" if means == "true" else "no")
        return out
